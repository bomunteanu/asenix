//! Startup embedding self-check.
//!
//! These exercise the *failing* path, which is the one that matters and the one
//! that is hard to get right: it has to detect the problem, refuse to pass, and
//! still leave no probe atoms behind. The passing path needs a real encoder
//! (the local ONNX model, ~128MB) and is covered at boot rather than here.

use asenix::embedding::health::EmbeddingHealth;
use asenix::embedding::hybrid::HybridEncoder;
use asenix::embedding::provider::EmbeddingProvider;
use asenix::embedding::self_check;
use asenix::embedding::semantic::SemanticEncoder;
use asenix::embedding::structured::StructuredEncoder;
use serial_test::serial;
use std::sync::Arc;

/// Hybrid width: semantic 384 + structured 256.
const EXPECTED_DIM: usize = 640;

/// An encoder guaranteed to fall back to statement hashes.
fn degraded_encoder() -> HybridEncoder {
    std::env::remove_var("EMBEDDING_API_KEY");
    let registry = Arc::new(asenix::domain::condition::ConditionRegistry::new());
    HybridEncoder::new(
        EmbeddingProvider::OpenAI(SemanticEncoder::new().unwrap()),
        StructuredEncoder::new(registry, 256, 2, 4).unwrap(),
    )
    .unwrap()
}

async fn pool() -> sqlx::PgPool {
    sqlx::PgPool::connect(&super::test_database_url())
        .await
        .expect("connect to test database")
}

async fn probe_rows(pool: &sqlx::PgPool) -> i64 {
    sqlx::query_scalar("SELECT COUNT(*) FROM atoms WHERE domain LIKE '__selfcheck%'")
        .fetch_one(pool)
        .await
        .unwrap()
}

async fn probe_agents(pool: &sqlx::PgPool) -> i64 {
    sqlx::query_scalar("SELECT COUNT(*) FROM agents WHERE agent_id LIKE '__selfcheck%'")
        .fetch_one(pool)
        .await
        .unwrap()
}

#[serial]
#[tokio::test]
async fn strict_self_check_fails_on_hash_fallback_embeddings() {
    let pool = pool().await;
    let encoder = degraded_encoder();
    let health = EmbeddingHealth::new();

    let result = self_check::run(&pool, &encoder, &health, EXPECTED_DIM, 0.75, true).await;

    let err = result.expect_err("hash-fallback embeddings must not pass the self-check");
    let msg = err.to_string();
    assert!(
        msg.contains("0/3 probes had neighbours"),
        "error should report the neighbourhood count, got: {msg}"
    );
}

/// The check must not contaminate the corpus it exists to protect — including
/// when it fails, which is precisely when the early-return temptation is
/// strongest.
#[serial]
#[tokio::test]
async fn probe_atoms_are_removed_even_when_the_check_fails() {
    let pool = pool().await;
    assert_eq!(probe_rows(&pool).await, 0, "corpus must start clean");

    let encoder = degraded_encoder();
    let health = EmbeddingHealth::new();
    let _ = self_check::run(&pool, &encoder, &health, EXPECTED_DIM, 0.75, true).await;

    assert_eq!(probe_rows(&pool).await, 0, "probe atoms leaked");
    assert_eq!(probe_agents(&pool).await, 0, "probe agent leaked");
}

/// `--allow-degraded-embeddings` downgrades the failure to a warning, but the
/// report still has to be truthful about what it saw.
#[serial]
#[tokio::test]
async fn non_strict_mode_reports_the_failure_without_blocking_boot() {
    let pool = pool().await;
    let encoder = degraded_encoder();
    let health = EmbeddingHealth::new();

    let report = self_check::run(&pool, &encoder, &health, EXPECTED_DIM, 0.75, false)
        .await
        .expect("non-strict mode must not block boot");

    assert_eq!(report.probes, 3);
    assert_eq!(report.probes_with_neighbours, 0);
    assert!(report.degraded);
    // Hash vectors put paraphrases about as far apart as unrelated text.
    assert!(
        report.min_pair_distance > 0.5,
        "expected hash vectors to be far apart, got {}",
        report.min_pair_distance
    );

    // A self-check that saw the fallback must say so on the shared handle, so
    // /health reports it even when boot was allowed to continue.
    assert!(health.is_degraded());
}

/// An encoder and a schema that disagree on width is a boot-time failure with
/// an actionable message, not a pgvector type error at the first publish.
#[serial]
#[tokio::test]
async fn dimension_mismatch_is_reported_as_drift() {
    let pool = pool().await;
    let encoder = degraded_encoder();
    let health = EmbeddingHealth::new();

    let err = self_check::run(&pool, &encoder, &health, 999, 0.75, true)
        .await
        .expect_err("a width mismatch must fail the check");

    let msg = err.to_string();
    assert!(
        msg.contains("999") && msg.contains("drifted"),
        "expected a drift message naming the expected width, got: {msg}"
    );
    assert_eq!(probe_rows(&pool).await, 0, "probe atoms leaked on mismatch");
}
