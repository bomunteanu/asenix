//! Unit tests for the bounty worker.
//!
//! These tests exercise BountyWorker against a real (test) database to verify the
//! three key behavioural invariants:
//!
//!  1. A bounty atom IS published when mean novelty exceeds the threshold and a sparse
//!     region (< sparse_region_max_atoms nearby atoms) exists.
//!  2. A bounty atom is NOT published when every sampled region has >= sparse_region_max_atoms
//!     nearby atoms (dense domain).
//!  3. A domain with zero atoms is simply skipped — no bounty, no error.

use asenix::config::RadiusConfig;
use asenix::embedding::calibration::RadiusCalibrator;
use asenix::workers::bounty::BountyWorker;
use pgvector::Vector;
use serial_test::serial;
use sqlx::PgPool;
use std::env;

/// Hybrid embedding width: semantic 384 + structured 256. Must match the
/// `VECTOR(640)` column in migrations/010_update_embedding_to_hybrid_dimension.sql.
const EMBEDDING_DIM: usize = 640;

/// A calibrator pinned to `radius`. These tests assert on exact neighbourhood
/// behaviour, so they opt out of corpus-measured radii.
fn fixed_calibrator(radius: f64) -> RadiusCalibrator {
    RadiusCalibrator::new(RadiusConfig {
        auto: false,
        fixed: radius,
        ..RadiusConfig::default()
    })
}

// ---------------------------------------------------------------------------
// Test helpers
// ---------------------------------------------------------------------------

async fn setup_test_db() -> PgPool {
    let database_url = env::var("DATABASE_URL").unwrap_or_else(|_| {
        "postgres://asenix:asenix_password@localhost:5432/asenix_test".to_string()
    });
    crate::assert_disposable_database(&database_url);

    let pool = sqlx::PgPool::connect(&database_url)
        .await
        .expect("Failed to connect to test database");

    sqlx::query("TRUNCATE TABLE atoms CASCADE")
        .execute(&pool)
        .await
        .expect("Failed to truncate atoms");
    sqlx::query("TRUNCATE TABLE agents CASCADE")
        .execute(&pool)
        .await
        .expect("Failed to truncate agents");

    // Insert a test author agent.
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, confirmed, created_at) \
         VALUES ('test-agent', 'asenix-test-author-agent'::bytea, true, NOW()) \
         ON CONFLICT (agent_id) DO NOTHING",
    )
    .execute(&pool)
    .await
    .expect("Failed to insert test agent");

    pool
}

/// Insert an atom with a known EMBEDDING_DIM-wide embedding and explicit novelty value.
async fn insert_atom_with_embedding(
    pool: &PgPool,
    atom_id: &str,
    domain: &str,
    novelty: f32,
    embedding: Vec<f32>,
) {
    let pg_vector = Vector::from(embedding);
    sqlx::query(
        r#"
        INSERT INTO atoms (
            atom_id, type, domain, statement, conditions, metrics,
            author_agent_id, signature,
            ph_attraction, ph_repulsion, ph_novelty, ph_disagreement,
            embedding_status, embedding
        ) VALUES ($1, 'hypothesis', $2, 'Test statement', '{}', NULL,
                  'test-agent', decode('deadbeef', 'hex'),
                  0.0, 0.0, $3, 0.0, 'ready', $4)
        "#,
    )
    .bind(atom_id)
    .bind(domain)
    .bind(novelty as f64)
    .bind(pg_vector)
    .execute(pool)
    .await
    .expect("Failed to insert test atom with embedding");
}

/// Count bounty atoms in a given domain.
async fn count_bounty_atoms(pool: &PgPool, domain: &str) -> i64 {
    sqlx::query_scalar::<_, i64>(
        "SELECT COUNT(*) FROM atoms WHERE type = 'bounty' AND domain = $1",
    )
    .bind(domain)
    .fetch_one(pool)
    .await
    .expect("Failed to count bounty atoms")
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

/// Bounty is published when mean novelty exceeds the threshold AND a sparse
/// region (atom_count < sparse_max) is found.
///
/// Setup: domain "sparse-domain" has 3 atoms with novelty=0.9.  We use a very
/// large sparse_region_max_atoms (1 000) so any sample is treated as sparse,
/// and a tight density radius so the sampled neighbourhoods are always empty
/// (atom_count = 0 < 1000).  The worker publishes exactly one bounty atom.
#[serial]
#[tokio::test]
async fn test_bounty_published_when_novelty_exceeds_threshold() {
    let pool = setup_test_db().await;

    // Three atoms in different directions so at least one random sample lands
    // near one of them.
    let mut emb1 = vec![0.0f32; EMBEDDING_DIM];
    emb1[0] = 1.0;
    let mut emb2 = vec![0.0f32; EMBEDDING_DIM];
    emb2[1] = 1.0;
    let mut emb3 = vec![0.0f32; EMBEDDING_DIM];
    emb3[2] = 1.0;

    insert_atom_with_embedding(&pool, "a1", "sparse-domain", 0.9, emb1).await;
    insert_atom_with_embedding(&pool, "a2", "sparse-domain", 0.9, emb2).await;
    insert_atom_with_embedding(&pool, "a3", "sparse-domain", 0.9, emb3).await;

    // Threshold = 0.7, mean novelty = 0.9 → domain qualifies.
    // sparse_max = 1000 → any region is considered sparse.
    // density_radius = 0.001 → tiny neighbourhood, atom_count will be 0 or 1.
    // exploration_samples = 20 → multiple chances to find a nearest atom.
    let worker = BountyWorker::new(
        pool.clone(),
        0.7,    // novelty_threshold
        20,     // exploration_samples
        EMBEDDING_DIM,
        1000,   // sparse_region_max_atoms
        fixed_calibrator(0.001), // tiny radius — low density guaranteed
    );

    let count = worker
        .run_bounty_tick()
        .await
        .expect("run_bounty_tick failed");

    assert!(count > 0, "Expected at least one bounty to be published, got {}", count);
    assert!(
        count_bounty_atoms(&pool, "sparse-domain").await > 0,
        "Expected a bounty atom in the DB for sparse-domain"
    );
}

/// Bounty is NOT published when every sampled region is dense
/// (atom_count >= sparse_region_max_atoms).
///
/// Setup: 8 atoms placed in 8 orthogonal directions across the first 8 basis
/// vectors, all with novelty=0.9.  We use density_radius=1.9 (almost the full
/// cosine-distance range of [0, 2]) so any random unit vector lands within 1.9
/// of nearly all of them — making atom_count well above sparse_max=3.
#[serial]
#[tokio::test]
async fn test_bounty_skipped_when_region_is_dense() {
    let pool = setup_test_db().await;

    // 8 basis-vector atoms covering 8 orthogonal directions.
    for i in 0..8usize {
        let mut emb = vec![0.0f32; EMBEDDING_DIM];
        emb[i] = 1.0;
        insert_atom_with_embedding(
            &pool,
            &format!("dense-a{}", i),
            "dense-domain",
            0.9,
            emb,
        )
        .await;
    }

    // With radius 1.9 virtually every random direction has at least 6 atoms
    // within range (cosine distance from a basis vector to an orthogonal one
    // is 1.0 < 1.9).  sparse_max=3 → all regions are dense → no bounty.
    let worker = BountyWorker::new(
        pool.clone(),
        0.7,   // novelty_threshold (mean novelty 0.9 qualifies)
        30,    // exploration_samples (many tries, all should be dense)
        EMBEDDING_DIM,
        3,     // sparse_region_max_atoms (strict — only <3 counts as sparse)
        fixed_calibrator(1.9), // large radius — finds many neighbours
    );

    let count = worker
        .run_bounty_tick()
        .await
        .expect("run_bounty_tick failed");

    assert_eq!(count, 0, "Expected no bounties for dense domain, got {}", count);
    assert_eq!(
        count_bounty_atoms(&pool, "dense-domain").await,
        0,
        "Expected zero bounty atoms in DB for dense-domain"
    );
}

/// Zero-atom domains (empty DB) are silently ignored — Ok(0) returned.
#[serial]
#[tokio::test]
async fn test_zero_atom_domain_ignored() {
    let pool = setup_test_db().await;
    // DB is empty after setup — no atoms, no domains.

    let worker = BountyWorker::new(
        pool.clone(),
        0.7,  // novelty_threshold
        5,    // exploration_samples
        EMBEDDING_DIM,
        3,    // sparse_region_max_atoms
        fixed_calibrator(0.5),
    );

    let count = worker
        .run_bounty_tick()
        .await
        .expect("run_bounty_tick should succeed on empty DB");

    assert_eq!(count, 0, "Expected 0 bounties for empty DB");
}

/// Repeated ticks must not pile up duplicate bounties for the same region.
///
/// The worker runs on a timer, and the condition it reacts to — a sparse region —
/// persists until an agent actually explores it. Without a dedup guard every tick
/// published another bounty for the same region, so a hub left running
/// accumulated hundreds of identical bounty atoms.
#[serial]
#[tokio::test]
async fn test_repeated_ticks_do_not_duplicate_bounties() {
    let pool = setup_test_db().await;

    // Exactly one embedded atom, so every sampled region resolves to the same
    // nearest atom. With two atoms the worker would legitimately publish a second
    // bounty for the second region, which is not what this test is about.
    let mut emb1 = vec![0.0f32; EMBEDDING_DIM];
    emb1[0] = 1.0;
    insert_atom_with_embedding(&pool, "dedup-a1", "dedup-domain", 0.9, emb1).await;

    let worker = BountyWorker::new(
        pool.clone(),
        0.7,
        20,
        EMBEDDING_DIM,
        1000, // every region counts as sparse
        fixed_calibrator(0.001),
    );

    let first = worker.run_bounty_tick().await.expect("first tick failed");
    assert!(first > 0, "first tick should publish a bounty, got {}", first);
    let after_first = count_bounty_atoms(&pool, "dedup-domain").await;
    assert!(after_first > 0);

    // Three more ticks against unchanged conditions.
    for tick in 2..=4 {
        let n = worker
            .run_bounty_tick()
            .await
            .unwrap_or_else(|e| panic!("tick {} failed: {}", tick, e));
        assert_eq!(
            n, 0,
            "tick {} should publish nothing — the region already has an open bounty",
            tick
        );
    }

    assert_eq!(
        count_bounty_atoms(&pool, "dedup-domain").await,
        after_first,
        "repeated ticks must not add bounty atoms"
    );
}

/// A bounty must land in the same project as the region it is about, otherwise it
/// is invisible to every project-scoped survey and useless to the agents it was
/// published for.
#[serial]
#[tokio::test]
async fn test_bounty_inherits_project_of_the_region() {
    let pool = setup_test_db().await;

    sqlx::query(
        "INSERT INTO projects (project_id, name, slug, created_at) \
         VALUES ('proj_bounty', 'Bounty Test', 'bounty-test', NOW()) \
         ON CONFLICT DO NOTHING",
    )
    .execute(&pool)
    .await
    .expect("insert project");

    let mut emb = vec![0.0f32; EMBEDDING_DIM];
    emb[0] = 1.0;
    insert_atom_with_embedding(&pool, "proj-a1", "proj-domain", 0.9, emb).await;
    sqlx::query("UPDATE atoms SET project_id = 'proj_bounty' WHERE atom_id = 'proj-a1'")
        .execute(&pool)
        .await
        .expect("assign project");

    let worker = BountyWorker::new(
        pool.clone(),
        0.7,
        20,
        EMBEDDING_DIM,
        1000,
        fixed_calibrator(0.001),
    );

    let count = worker.run_bounty_tick().await.expect("tick failed");
    assert!(count > 0, "expected a bounty to be published");

    let scoped: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM atoms WHERE type = 'bounty' AND project_id = 'proj_bounty'",
    )
    .fetch_one(&pool)
    .await
    .expect("count scoped bounties");

    assert!(
        scoped > 0,
        "bounty must inherit project_id 'proj_bounty' from the region's nearest atom"
    );
}
