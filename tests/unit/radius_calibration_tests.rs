//! Automatic neighbourhood-radius calibration.
//!
//! These run against a real Postgres + pgvector, because the whole point of the
//! feature is that the radius comes out of the corpus rather than out of the
//! config file — there is nothing to test without real vectors and a real
//! `<=>` operator.
//!
//! The geometry is chosen so the expected answer is exact rather than
//! approximate. Distinct basis vectors have a cosine distance of exactly 1.0, so
//! a corpus of basis vectors has a k-dist distribution that is a single spike at
//! 1.0 for every k, and the median must be 1.0. Identical vectors sit at exactly
//! 0.0. That lets us assert equality instead of guessing at tolerances.

use asenix::config::RadiusConfig;
use asenix::embedding::calibration::{RadiusCalibrator, RadiusScope, RadiusSource};
use pgvector::Vector;
use serial_test::serial;
use sqlx::PgPool;
use std::env;

/// Hybrid embedding width: semantic 384 + structured 256. Must match the
/// `VECTOR(640)` column in migrations/010_update_embedding_to_hybrid_dimension.sql.
const EMBEDDING_DIM: usize = 640;

async fn setup_test_db() -> PgPool {
    let database_url = env::var("DATABASE_URL").unwrap_or_else(|_| {
        "postgres://asenix:asenix_password@localhost:5432/asenix_test".to_string()
    });

    let pool = sqlx::PgPool::connect(&database_url)
        .await
        .expect("Failed to connect to test database");

    sqlx::query("TRUNCATE TABLE atoms CASCADE")
        .execute(&pool)
        .await
        .expect("truncate atoms");
    sqlx::query("TRUNCATE TABLE agents CASCADE")
        .execute(&pool)
        .await
        .expect("truncate agents");

    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, confirmed, created_at) \
         VALUES ('calib-agent', 'asenix-calibration-test-agent'::bytea, true, NOW()) \
         ON CONFLICT DO NOTHING",
    )
    .execute(&pool)
    .await
    .expect("insert test agent");

    pool
}

async fn insert_atom(pool: &PgPool, atom_id: &str, project_id: Option<&str>, embedding: Vec<f32>) {
    assert_eq!(embedding.len(), EMBEDDING_DIM);
    sqlx::query(
        r#"
        INSERT INTO atoms (
            atom_id, type, domain, project_id, statement, conditions, metrics,
            author_agent_id, signature,
            ph_attraction, ph_repulsion, ph_novelty, ph_disagreement,
            embedding_status, embedding
        ) VALUES ($1, 'finding', 'calib', $2, 'Test statement', '{}', NULL,
                  'calib-agent', decode('deadbeef', 'hex'),
                  0.0, 0.0, 0.5, 0.0, 'ready', $3)
        "#,
    )
    .bind(atom_id)
    .bind(project_id)
    .bind(Vector::from(embedding))
    .execute(pool)
    .await
    .expect("insert atom");
}

/// Unit vector along axis `i`. Cosine distance between any two distinct such
/// vectors is exactly 1.0.
fn basis_vector(i: usize) -> Vec<f32> {
    let mut v = vec![0.0f32; EMBEDDING_DIM];
    v[i % EMBEDDING_DIM] = 1.0;
    v
}

/// Insert `n` mutually orthogonal atoms.
async fn insert_orthogonal_corpus(pool: &PgPool, n: usize, project_id: Option<&str>) {
    for i in 0..n {
        insert_atom(pool, &format!("orth-{}", i), project_id, basis_vector(i)).await;
    }
}

fn config(overrides: impl FnOnce(&mut RadiusConfig)) -> RadiusConfig {
    let mut c = RadiusConfig::default();
    overrides(&mut c);
    c
}

// ---------------------------------------------------------------------------
// Cold start
// ---------------------------------------------------------------------------

#[serial]
#[tokio::test]
async fn empty_corpus_falls_back_to_bootstrap() {
    let pool = setup_test_db().await;
    let calibrator = RadiusCalibrator::new(config(|c| c.bootstrap = 0.42));

    let result = calibrator
        .measure(&pool, &RadiusScope::Global)
        .await
        .expect("measure on empty corpus should not error");

    assert_eq!(result.source, RadiusSource::Bootstrap);
    assert_eq!(result.radius, 0.42);
    assert_eq!(result.corpus_size, 0);
}

#[serial]
#[tokio::test]
async fn corpus_below_min_atoms_falls_back_to_bootstrap() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 5, None).await;

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 25;
        c.bootstrap = 0.9;
    }));

    let result = calibrator
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();

    assert_eq!(result.source, RadiusSource::Bootstrap);
    assert_eq!(result.radius, 0.9);
    assert_eq!(result.corpus_size, 5);
}

/// `target_neighbours` larger than the corpus means no atom has a k-th
/// neighbour, so there is nothing to measure.
#[serial]
#[tokio::test]
async fn target_neighbours_exceeding_corpus_falls_back_to_bootstrap() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 10, None).await;

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 2;
        c.target_neighbours = 50;
        c.bootstrap = 0.77;
    }));

    let result = calibrator
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();

    assert_eq!(result.source, RadiusSource::Bootstrap);
    assert_eq!(result.radius, 0.77);
}

// ---------------------------------------------------------------------------
// Measurement
// ---------------------------------------------------------------------------

/// In an orthogonal corpus every pairwise distance is exactly 1.0, so the k-dist
/// median is exactly 1.0 for any k within range.
#[serial]
#[tokio::test]
async fn measures_the_kth_neighbour_distance_of_a_known_geometry() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;

    for k in [1usize, 3, 10] {
        let calibrator = RadiusCalibrator::new(config(|c| {
            c.min_atoms = 10;
            c.target_neighbours = k;
            c.max = 2.0; // do not clamp the expected 1.0
        }));

        let result = calibrator
            .measure(&pool, &RadiusScope::Global)
            .await
            .unwrap();

        assert_eq!(
            result.source,
            RadiusSource::Measured,
            "k={} should be measured, got {:?}",
            k,
            result.source
        );
        assert!(
            (result.radius - 1.0).abs() < 1e-6,
            "k={}: orthogonal corpus must yield radius 1.0, got {}",
            k,
            result.radius
        );
        assert_eq!(result.corpus_size, 30);
        assert!(result.sampled > 0);
    }
}

/// A corpus of identical vectors has every distance at 0.0, which would make the
/// radius useless. The `min` floor is what stops that.
#[serial]
#[tokio::test]
async fn near_duplicate_corpus_is_clamped_to_the_floor() {
    let pool = setup_test_db().await;
    for i in 0..30 {
        insert_atom(&pool, &format!("dup-{}", i), None, basis_vector(0)).await;
    }

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 10;
        c.target_neighbours = 3;
        c.min = 0.05;
    }));

    let result = calibrator
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();

    assert_eq!(result.source, RadiusSource::Clamped);
    assert_eq!(result.radius, 0.05);
}

/// A measurement above `max` is capped rather than allowed to swallow the corpus.
#[serial]
#[tokio::test]
async fn measurement_above_max_is_clamped_to_the_ceiling() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 10;
        c.target_neighbours = 3;
        c.max = 0.6; // true k-dist is 1.0
    }));

    let result = calibrator
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();

    assert_eq!(result.source, RadiusSource::Clamped);
    assert_eq!(result.radius, 0.6);
}

/// The self-scaling property, and the reason a hardcoded radius goes stale:
/// densifying the corpus must pull the radius down on its own.
#[serial]
#[tokio::test]
async fn radius_shrinks_as_the_corpus_densifies() {
    let pool = setup_test_db().await;

    // Sparse phase: 30 mutually orthogonal atoms, all distances 1.0.
    insert_orthogonal_corpus(&pool, 30, None).await;

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 10;
        c.target_neighbours = 1;
        c.min = 0.001;
        c.max = 2.0;
    }));

    let sparse = calibrator
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap()
        .radius;

    // Dense phase: give every atom a close companion. Each original atom's
    // nearest neighbour is now its companion rather than an orthogonal atom.
    for i in 0..30 {
        let mut v = basis_vector(i);
        // Tilt slightly off-axis: still overwhelmingly aligned with axis i.
        v[(i + 1) % EMBEDDING_DIM] = 0.05;
        insert_atom(&pool, &format!("near-{}", i), None, v).await;
    }

    let dense = calibrator
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap()
        .radius;

    assert!(
        dense < sparse,
        "densifying the corpus must shrink the radius: sparse={} dense={}",
        sparse,
        dense
    );
    assert!(
        dense < 0.1,
        "companions are nearly parallel, so the 1-NN distance should be small, got {}",
        dense
    );
}

// ---------------------------------------------------------------------------
// Scoping
// ---------------------------------------------------------------------------

/// Two projects on one hub can have different geometry, so each gets its own
/// radius rather than sharing a hub-wide average.
#[serial]
#[tokio::test]
async fn projects_are_calibrated_independently() {
    let pool = setup_test_db().await;

    sqlx::query(
        "INSERT INTO projects (project_id, name, slug, created_at)
         VALUES ('proj_sparse', 'Sparse', 'sparse', NOW()),
                ('proj_dense',  'Dense',  'dense',  NOW())
         ON CONFLICT DO NOTHING",
    )
    .execute(&pool)
    .await
    .expect("insert projects");

    // Sparse project: mutually orthogonal, distances 1.0.
    for i in 0..30 {
        insert_atom(&pool, &format!("s-{}", i), Some("proj_sparse"), basis_vector(i)).await;
    }
    // Dense project: all identical, distances 0.0.
    for i in 0..30 {
        insert_atom(&pool, &format!("d-{}", i), Some("proj_dense"), basis_vector(7)).await;
    }

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 10;
        c.target_neighbours = 3;
        c.min = 0.01;
        c.max = 2.0;
    }));

    let sparse = calibrator
        .measure(&pool, &RadiusScope::Project("proj_sparse".into()))
        .await
        .unwrap();
    let dense = calibrator
        .measure(&pool, &RadiusScope::Project("proj_dense".into()))
        .await
        .unwrap();

    assert_eq!(sparse.corpus_size, 30, "sparse scope must exclude the other project");
    assert_eq!(dense.corpus_size, 30, "dense scope must exclude the other project");
    assert!(
        (sparse.radius - 1.0).abs() < 1e-6,
        "sparse project radius should be 1.0, got {}",
        sparse.radius
    );
    assert_eq!(
        dense.radius, 0.01,
        "identical vectors should clamp to the floor"
    );
}

#[serial]
#[tokio::test]
async fn calibrate_all_covers_global_and_every_project() {
    let pool = setup_test_db().await;

    sqlx::query(
        "INSERT INTO projects (project_id, name, slug, created_at)
         VALUES ('proj_a', 'A', 'a', NOW()) ON CONFLICT DO NOTHING",
    )
    .execute(&pool)
    .await
    .expect("insert project");

    for i in 0..30 {
        insert_atom(&pool, &format!("a-{}", i), Some("proj_a"), basis_vector(i)).await;
    }

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 10;
        c.target_neighbours = 3;
        c.max = 2.0;
    }));

    let scopes = calibrator.calibrate_all(&pool).await.unwrap();
    assert_eq!(scopes, 2, "expected the global scope plus one project");

    assert!(calibrator.current(&RadiusScope::Global).await.is_some());
    assert!(calibrator
        .current(&RadiusScope::Project("proj_a".into()))
        .await
        .is_some());
}

// ---------------------------------------------------------------------------
// Caching and manual override
// ---------------------------------------------------------------------------

/// Reads must be served from cache: they happen on the hot path of every
/// neighbourhood query and must not hit the database.
#[serial]
#[tokio::test]
async fn radius_reads_are_served_from_cache() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 10;
        c.target_neighbours = 3;
        c.bootstrap = 0.75;
        c.max = 2.0;
    }));

    // Before any calibration the cached read returns the bootstrap value.
    assert_eq!(calibrator.radius(&RadiusScope::Global).await, 0.75);

    calibrator.calibrate(&pool, &RadiusScope::Global).await.unwrap();

    let cached = calibrator.radius(&RadiusScope::Global).await;
    assert!(
        (cached - 1.0).abs() < 1e-6,
        "cached radius should be the measured 1.0, got {}",
        cached
    );
}

/// A project with no calibration of its own inherits the hub's, which is a better
/// guess than the hardcoded bootstrap constant.
#[serial]
#[tokio::test]
async fn uncalibrated_project_inherits_the_global_radius() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 10;
        c.target_neighbours = 3;
        c.bootstrap = 0.75;
        c.max = 2.0;
    }));

    calibrator.calibrate(&pool, &RadiusScope::Global).await.unwrap();

    let inherited = calibrator
        .radius(&RadiusScope::Project("never-calibrated".into()))
        .await;
    assert!(
        (inherited - 1.0).abs() < 1e-6,
        "should inherit the global 1.0 rather than the 0.75 bootstrap, got {}",
        inherited
    );
}

/// `auto = false` must pin the radius and skip measurement entirely, so an
/// operator can always take manual control.
#[serial]
#[tokio::test]
async fn fixed_mode_ignores_the_corpus() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;

    let calibrator = RadiusCalibrator::new(config(|c| {
        c.auto = false;
        c.fixed = 0.33;
    }));

    let result = calibrator
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();
    assert_eq!(result.source, RadiusSource::Fixed);
    assert_eq!(result.radius, 0.33);

    assert_eq!(calibrator.radius(&RadiusScope::Global).await, 0.33);
    assert_eq!(
        calibrator.calibrate_all(&pool).await.unwrap(),
        0,
        "fixed mode should not calibrate any scope"
    );
}

/// Retracted and archived atoms are excluded from every neighbourhood query, so
/// they must not influence the radius either.
#[serial]
#[tokio::test]
async fn retracted_and_archived_atoms_are_excluded() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;

    let before = {
        let calibrator = RadiusCalibrator::new(config(|c| c.min_atoms = 10));
        calibrator
            .measure(&pool, &RadiusScope::Global)
            .await
            .unwrap()
            .corpus_size
    };

    sqlx::query("UPDATE atoms SET retracted = true WHERE atom_id = 'orth-0'")
        .execute(&pool)
        .await
        .unwrap();
    sqlx::query("UPDATE atoms SET archived = true WHERE atom_id = 'orth-1'")
        .execute(&pool)
        .await
        .unwrap();

    let after = {
        let calibrator = RadiusCalibrator::new(config(|c| c.min_atoms = 10));
        calibrator
            .measure(&pool, &RadiusScope::Global)
            .await
            .unwrap()
            .corpus_size
    };

    assert_eq!(
        after,
        before - 2,
        "retracted and archived atoms must drop out of the calibration corpus"
    );
}

// ---------------------------------------------------------------------------
// Degraded embeddings
//
// The k-dist statistic is only meaningful if the vectors it is computed over
// carry semantic signal. When the semantic encoder falls back to hashing
// statements they do not, and a radius derived from them is a number with no
// referent. These tests pin the rule that such a radius is never reported as
// `measured`.
// ---------------------------------------------------------------------------

use asenix::embedding::health::EmbeddingHealth;

#[serial]
#[tokio::test]
async fn a_degraded_encoder_downgrades_a_measurable_corpus() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;

    // Same corpus, same config, two calibrators — the only difference is
    // whether the process knows its encoder fell back.
    let clean = RadiusCalibrator::new(config(|c| c.min_atoms = 10))
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();
    assert_eq!(clean.source, RadiusSource::Measured);

    let health = EmbeddingHealth::new();
    health.mark_unconfigured("no endpoint");
    let degraded = RadiusCalibrator::new(config(|c| c.min_atoms = 10))
        .with_health(health)
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();

    assert_eq!(degraded.source, RadiusSource::Degraded);
    assert!(!degraded.source.is_trustworthy());
    // The radius itself is still served, so nothing downstream divides by zero.
    assert_eq!(degraded.radius, clean.radius);
}

#[serial]
#[tokio::test]
async fn poisoned_atoms_downgrade_even_a_healthy_process() {
    // A restart clears the in-memory flag but not the corrupted vectors. The
    // corpus has to carry the evidence, or a bounce launders the degradation.
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;
    sqlx::query("UPDATE atoms SET embedding_degraded = true WHERE atom_id = 'orth-0'")
        .execute(&pool)
        .await
        .unwrap();

    // Fresh calibrator, health never marked — exactly the post-restart state.
    let calibrated = RadiusCalibrator::new(config(|c| c.min_atoms = 10))
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();

    assert_eq!(calibrated.source, RadiusSource::Degraded);
    assert_eq!(calibrated.degraded_atoms, 1);
}

#[serial]
#[tokio::test]
async fn degraded_atoms_are_excluded_from_the_measurement() {
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;

    let before = RadiusCalibrator::new(config(|c| c.min_atoms = 10))
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap()
        .corpus_size;

    sqlx::query("UPDATE atoms SET embedding_degraded = true WHERE atom_id IN ('orth-0', 'orth-1')")
        .execute(&pool)
        .await
        .unwrap();

    let after = RadiusCalibrator::new(config(|c| c.min_atoms = 10))
        .measure(&pool, &RadiusScope::Global)
        .await
        .unwrap();

    assert_eq!(
        after.corpus_size,
        before - 2,
        "hash-fallback atoms must not contribute to the k-dist sample"
    );
    assert_eq!(after.degraded_atoms, 2);
}

#[serial]
#[tokio::test]
async fn a_wholly_degraded_corpus_reports_degraded_not_bootstrap() {
    // The failure mode this guards: every atom is poisoned, so the clean corpus
    // is empty, and the honest-looking answer is "too few atoms to calibrate".
    // That reads as a cold-start problem and hides a data-integrity one.
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;
    sqlx::query("UPDATE atoms SET embedding_degraded = true")
        .execute(&pool)
        .await
        .unwrap();

    let calibrated = RadiusCalibrator::new(config(|c| {
        c.min_atoms = 10;
        c.bootstrap = 0.42;
    }))
    .measure(&pool, &RadiusScope::Global)
    .await
    .unwrap();

    assert_eq!(calibrated.source, RadiusSource::Degraded);
    assert_eq!(calibrated.corpus_size, 0);
    assert_eq!(calibrated.degraded_atoms, 30);
    assert_eq!(calibrated.radius, 0.42, "still serves a usable radius");
}

#[serial]
#[tokio::test]
async fn fixed_radius_is_unaffected_by_degradation() {
    // Pinning the radius is an explicit operator decision that does not depend
    // on corpus geometry, so degradation has nothing to invalidate.
    let pool = setup_test_db().await;
    insert_orthogonal_corpus(&pool, 30, None).await;
    sqlx::query("UPDATE atoms SET embedding_degraded = true")
        .execute(&pool)
        .await
        .unwrap();

    let health = EmbeddingHealth::new();
    health.mark_unconfigured("no endpoint");
    let calibrated = RadiusCalibrator::new(config(|c| {
        c.auto = false;
        c.fixed = 0.6;
    }))
    .with_health(health)
    .measure(&pool, &RadiusScope::Global)
    .await
    .unwrap();

    assert_eq!(calibrated.source, RadiusSource::Fixed);
    assert_eq!(calibrated.radius, 0.6);
}
