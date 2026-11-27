//! The embedding worker's pheromone step, driven with hand-made vectors.
//!
//! These cover the repairs that live in the worker: objective-only attraction
//! (1), crediting the improving atom (2), per-project calibration and exact
//! novelty (4), per-atom decay (8), `ready` written last, and skipping an atom
//! that was already processed. The encoder is never called —
//! `process_with_vector` takes the vector directly — so no model is loaded.

use asenix::config::Config;
use asenix::db::graph_cache::GraphCache;
use asenix::embedding::calibration::{RadiusCalibrator, RadiusScope, RadiusSource};
use asenix::embedding::hybrid::HybridEncoder;
use asenix::embedding::provider::EmbeddingProvider;
use asenix::embedding::semantic::SemanticEncoder;
use asenix::embedding::structured::StructuredEncoder;
use asenix::workers::embedding_queue::{EmbeddingQueue, ProcessOutcome};
use serde_json::{json, Value};
use serial_test::serial;
use sqlx::Row;
use std::sync::Arc;

const DIM: usize = 640;

/// A worker plus a handle on its calibrator (clones share one cache).
fn worker(pool: sqlx::PgPool, config: Config) -> (EmbeddingQueue, RadiusCalibrator) {
    std::env::remove_var("EMBEDDING_API_KEY");
    let encoder = HybridEncoder::new(
        EmbeddingProvider::OpenAI(SemanticEncoder::new().unwrap()),
        StructuredEncoder::new(Arc::new(asenix::domain::condition::ConditionRegistry::new()), 256, 2, 4)
            .unwrap(),
    )
    .unwrap();
    let (_tx, rx) = tokio::sync::mpsc::channel(8);
    let calibrator = RadiusCalibrator::new(config.radius.clone());
    let queue = EmbeddingQueue::new(
        pool,
        config,
        Arc::new(tokio::sync::RwLock::new(GraphCache::new())),
        encoder,
        rx,
        tokio_util::sync::CancellationToken::new(),
        calibrator.clone(),
    );
    (queue, calibrator)
}

/// Clean tables (via the shared helper) and return a pool.
async fn setup() -> sqlx::PgPool {
    let _app = super::setup_test_app().await;
    let pool = sqlx::PgPool::connect(&super::test_database_url()).await.unwrap();
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, api_token, confirmed, created_at)
         VALUES ('worker-agent', 'k'::bytea, 'worker-token', true, NOW())",
    )
    .execute(&pool)
    .await
    .unwrap();
    pool
}

async fn project(pool: &sqlx::PgPool, id: &str, metric: &str, goal: &str) {
    sqlx::query(
        "INSERT INTO projects (project_id, name, slug, objective_metric, objective_goal)
         VALUES ($1, $1, $1, $2, $3)
         ON CONFLICT (project_id) DO UPDATE SET objective_metric = $2, objective_goal = $3",
    )
    .bind(id)
    .bind(metric)
    .bind(goal)
    .execute(pool)
    .await
    .unwrap();
}

/// A published-but-not-yet-embedded finding, as `publish` leaves it.
async fn pending_atom(pool: &sqlx::PgPool, id: &str, project_id: &str, metrics: Option<Value>) {
    sqlx::query(
        "INSERT INTO atoms (atom_id, type, domain, project_id, statement, conditions, metrics,
                            author_agent_id, signature, embedding_status)
         VALUES ($1, 'finding', 'worker', $2, $1, '{}', $3, 'worker-agent', decode('00','hex'), 'pending')",
    )
    .bind(id)
    .bind(project_id)
    .bind(metrics)
    .execute(pool)
    .await
    .unwrap();
}

fn planar(theta: f64) -> Vec<f32> {
    let mut v = vec![0.0f32; DIM];
    v[0] = theta.cos() as f32;
    v[1] = theta.sin() as f32;
    v
}

fn basis(i: usize) -> Vec<f32> {
    let mut v = vec![0.0f32; DIM];
    v[i] = 1.0;
    v
}

async fn pheromones(pool: &sqlx::PgPool, id: &str) -> (f64, f64, String) {
    let r = sqlx::query("SELECT ph_attraction, ph_novelty, embedding_status FROM atoms WHERE atom_id = $1")
        .bind(id)
        .fetch_one(pool)
        .await
        .unwrap();
    (
        r.get::<f32, _>("ph_attraction") as f64,
        r.get::<f32, _>("ph_novelty") as f64,
        r.get("embedding_status"),
    )
}

/// `ready` is set by the pheromone step, and an atom delivered twice (fallback
/// poll plus channel) is applied once.
#[serial]
#[tokio::test]
async fn ready_comes_with_the_pheromones_and_reprocessing_is_skipped() {
    let pool = setup().await;
    project(&pool, "wp-ready", "accuracy", "maximize").await;
    let (queue, _) = worker(pool.clone(), super::test_config());

    pending_atom(&pool, "r-a", "wp-ready", Some(json!({"accuracy": 0.80}))).await;
    pending_atom(&pool, "r-b", "wp-ready", Some(json!({"accuracy": 0.88}))).await;

    assert_eq!(queue.process_with_vector("r-a", &planar(0.0), false).await.unwrap(), ProcessOutcome::Processed);
    assert_eq!(pheromones(&pool, "r-b").await.2, "pending");
    assert_eq!(queue.process_with_vector("r-b", &planar(0.01), false).await.unwrap(), ProcessOutcome::Processed);

    let (a_attr, a_nov, a_status) = pheromones(&pool, "r-a").await;
    let (b_attr, b_nov, b_status) = pheromones(&pool, "r-b").await;
    assert_eq!((a_status.as_str(), b_status.as_str()), ("ready", "ready"));
    assert!((a_attr - 0.1).abs() < 1e-5, "0.80 -> 0.88 boosts A by 0.1, got {a_attr}");
    assert!((b_attr - 0.1).abs() < 1e-5, "B inherits A's post-boost attraction, got {b_attr}");
    assert!((a_nov - 0.5).abs() < 1e-6 && (b_nov - 0.5).abs() < 1e-6);

    // Delivered again: nothing changes.
    assert_eq!(queue.process_with_vector("r-b", &planar(0.01), false).await.unwrap(), ProcessOutcome::AlreadyReady);
    assert_eq!(queue.process_atom("r-a").await.unwrap(), ProcessOutcome::AlreadyReady);
    assert_eq!(pheromones(&pool, "r-a").await, (a_attr, a_nov, a_status));
    assert_eq!(pheromones(&pool, "r-b").await, (b_attr, b_nov, b_status));
}

/// Repairs 1 and 2 through the worker: a minimised objective earns attraction
/// when it improves and not when it worsens, a side metric moves nothing, and
/// the improving atom starts at the post-boost neighbourhood mean.
#[serial]
#[tokio::test]
async fn only_the_oriented_objective_drives_attraction() {
    let pool = setup().await;
    project(&pool, "wp-loss", "loss", "minimize").await;
    let config = super::test_config();
    let f = asenix::domain::pheromone::per_atom_decay_factor(config.pheromone.decay_half_life_atoms as f64);
    let (queue, _) = worker(pool.clone(), config);

    pending_atom(&pool, "l-a", "wp-loss", Some(json!({"loss": 0.30, "throughput": 100.0}))).await;
    pending_atom(&pool, "l-b", "wp-loss", Some(json!({"loss": 0.25, "throughput": 50.0}))).await;
    pending_atom(&pool, "l-c", "wp-loss", Some(json!({"loss": 0.60, "throughput": 1000.0}))).await;

    queue.process_with_vector("l-a", &planar(0.00), false).await.unwrap();
    queue.process_with_vector("l-b", &planar(0.01), false).await.unwrap();
    let boost = 0.05 / 0.30;
    assert!((pheromones(&pool, "l-a").await.0 - boost).abs() < 1e-5, "loss 0.30 -> 0.25 must boost A");
    assert!((pheromones(&pool, "l-b").await.0 - boost).abs() < 1e-5, "B is credited with the post-boost mean");

    // Worse loss, much better side metric: no boost, only one atom of decay.
    queue.process_with_vector("l-c", &planar(0.02), false).await.unwrap();
    let decayed = boost * f;
    assert!((pheromones(&pool, "l-a").await.0 - decayed).abs() < 1e-5, "a worse loss must not boost A");
    assert!((pheromones(&pool, "l-b").await.0 - decayed).abs() < 1e-5);
    assert!((pheromones(&pool, "l-c").await.0 - decayed).abs() < 1e-5, "C inherits the decayed mean");
}

/// Repair 8: attraction halves every `decay_half_life_atoms` atoms published
/// in the same project, with no timer, and other projects do not count.
#[serial]
#[tokio::test]
async fn decay_is_per_atom_published_and_scoped_to_the_project() {
    let pool = setup().await;
    project(&pool, "wp-decay", "accuracy", "maximize").await;
    project(&pool, "wp-other", "accuracy", "maximize").await;
    let config = super::test_config();
    let half_life = config.pheromone.decay_half_life_atoms as usize;
    let (queue, _) = worker(pool.clone(), config);

    pending_atom(&pool, "d-x", "wp-decay", None).await;
    queue.process_with_vector("d-x", &basis(0), false).await.unwrap();
    sqlx::query("UPDATE atoms SET ph_attraction = 1.0 WHERE atom_id = 'd-x'").execute(&pool).await.unwrap();

    // Orthogonal vectors: none of these is a neighbour of d-x.
    for i in 0..half_life {
        let id = format!("d-{}", i);
        pending_atom(&pool, &id, "wp-decay", None).await;
        queue.process_with_vector(&id, &basis(1 + i), false).await.unwrap();
    }
    let after = pheromones(&pool, "d-x").await.0;
    assert!((after - 0.5).abs() < 1e-4, "one half-life of publishes must halve attraction, got {after}");

    for i in 0..half_life {
        let id = format!("o-{}", i);
        pending_atom(&pool, &id, "wp-other", None).await;
        queue.process_with_vector(&id, &basis(100 + i), false).await.unwrap();
    }
    assert_eq!(pheromones(&pool, "d-x").await.0, after, "another project's publishes must not decay this one");
}

/// Repair 4: a project is calibrated from its own corpus once 10 atoms are
/// embedded — no timer, no global radius — and after radius changes every
/// atom's novelty is still exactly 1 / (1 + neighbours within the radius).
#[serial]
#[tokio::test]
async fn project_radius_is_calibrated_at_ten_atoms_and_novelty_stays_exact() {
    let pool = setup().await;
    project(&pool, "wp-calib", "accuracy", "maximize").await;
    let mut config = super::test_config();
    config.radius.auto = true;
    config.radius.min_atoms = 10;
    config.radius.target_neighbours = 3;
    config.radius.recalibrate_growth = 1.25;
    config.radius.bootstrap = 1.5; // every atom on the arc is a neighbour
    config.radius.min = 1e-6;
    config.radius.max = 2.0;
    config.radius.sample_size = 100_000;
    let (queue, calibrator) = worker(pool.clone(), config);
    let scope = RadiusScope::Project("wp-calib".into());

    // Uneven spacing, so the density (and the k-dist) changes as atoms arrive.
    let theta = |i: usize| (i as f64).powf(1.3) * 0.004;
    for i in 0..60 {
        let id = format!("c-{:02}", i);
        pending_atom(&pool, &id, "wp-calib", None).await;
        queue.process_with_vector(&id, &planar(theta(i)), false).await.unwrap();

        let (radius, source, cal) = calibrator.describe(&scope).await;
        if i < 10 {
            // 10 atoms are embedded only once the 10th has finished; the check
            // runs as the next atom starts.
            assert_eq!(source, RadiusSource::Bootstrap, "atom {i}: too early to measure");
            assert_eq!(radius, 1.5);
        } else if i == 10 {
            assert_eq!(source, RadiusSource::Measured, "the 11th atom must trigger a measurement of 10");
            assert_eq!(cal.unwrap().corpus_size, 10);
        }
    }
    let (radius, _, cal) = calibrator.describe(&scope).await;
    assert!(cal.unwrap().corpus_size > 40, "growth must have re-measured the radius");
    assert!(radius < 0.5, "measured radius should be far below the bootstrap, got {radius}");

    let rows = sqlx::query(
        "SELECT a.atom_id, a.ph_novelty,
                (SELECT COUNT(*) FROM atoms n
                 WHERE n.project_id = a.project_id AND n.atom_id <> a.atom_id
                   AND n.embedding_status = 'ready'
                   AND (n.embedding <=> a.embedding) < $2) AS k
         FROM atoms a WHERE a.project_id = $1",
    )
    .bind("wp-calib")
    .bind(radius)
    .fetch_all(&pool)
    .await
    .unwrap();
    assert_eq!(rows.len(), 60);
    for r in rows {
        let novelty = r.get::<f32, _>("ph_novelty") as f64;
        let k: i64 = r.get("k");
        let expected = 1.0 / (1.0 + k as f64);
        assert!(
            (novelty - expected).abs() < 1e-6,
            "{}: stored novelty {novelty} but {k} neighbours within {radius}",
            r.get::<String, _>("atom_id")
        );
    }
}
