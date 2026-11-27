//! Claim expiry.
//!
//! Claims are how agents avoid duplicating each other's work: an agent claims an
//! atom, others see it taken. If expiry stops working, abandoned claims pin
//! directions forever and the swarm stops exploring them — a silent failure, since
//! nothing errors.
//!
//! Replaces the salvageable part of the former `tests/unit/phase6_workers_tests.rs`,
//! which imported `crate::workers::*` (these are external tests, so the crate is
//! `asenix`) and a `workers::staleness::StalenessWorker` that does not exist —
//! staleness lives in the bounty worker and is covered by `bounty_worker_tests`.

use asenix::workers::claims::ClaimsExpiryWorker;
use chrono::{Duration, Utc};
use serial_test::serial;
use sqlx::PgPool;
use std::env;

async fn setup_test_db() -> PgPool {
    let database_url = env::var("DATABASE_URL").unwrap_or_else(|_| {
        "postgres://asenix:asenix_password@localhost:5432/asenix_test".to_string()
    });
    crate::assert_disposable_database(&database_url);

    let pool = sqlx::PgPool::connect(&database_url)
        .await
        .expect("Failed to connect to test database");

    for table in ["claims", "atoms", "agents"] {
        sqlx::query(&format!("TRUNCATE TABLE {} CASCADE", table))
            .execute(&pool)
            .await
            .unwrap_or_else(|e| panic!("truncate {table}: {e}"));
    }

    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, confirmed, created_at) \
         VALUES ('claims-agent', 'asenix-claims-test-agent'::bytea, true, NOW()) \
         ON CONFLICT DO NOTHING",
    )
    .execute(&pool)
    .await
    .expect("insert test agent");

    for atom_id in ["claim-atom-1", "claim-atom-2"] {
        sqlx::query(
            "INSERT INTO atoms (atom_id, type, domain, statement, conditions, metrics,
                                author_agent_id, signature, embedding_status)
             VALUES ($1, 'finding', 'claims_test', 'Claimable atom', '{}', NULL,
                     'claims-agent', decode('deadbeef','hex'), 'pending')",
        )
        .bind(atom_id)
        .execute(&pool)
        .await
        .expect("insert test atom");
    }

    pool
}

async fn insert_claim(pool: &PgPool, claim_id: &str, atom_id: &str, expires_in: Duration) {
    sqlx::query(
        "INSERT INTO claims (claim_id, agent_id, atom_id, expires_at, active)
         VALUES ($1, 'claims-agent', $2, $3, TRUE)",
    )
    .bind(claim_id)
    .bind(atom_id)
    .bind(Utc::now() + expires_in)
    .execute(pool)
    .await
    .expect("insert claim");
}

async fn is_active(pool: &PgPool, claim_id: &str) -> bool {
    sqlx::query_scalar::<_, bool>("SELECT active FROM claims WHERE claim_id = $1")
        .bind(claim_id)
        .fetch_one(pool)
        .await
        .expect("claim should exist")
}

#[serial]
#[tokio::test]
async fn expiry_deactivates_only_claims_past_their_deadline() {
    let pool = setup_test_db().await;

    insert_claim(&pool, "expired", "claim-atom-1", Duration::hours(-1)).await;
    insert_claim(&pool, "live", "claim-atom-2", Duration::hours(1)).await;

    ClaimsExpiryWorker::new(pool.clone())
        .run_expiry_check()
        .await
        .expect("expiry check should succeed");

    assert!(
        !is_active(&pool, "expired").await,
        "a claim whose expires_at has passed must be deactivated"
    );
    assert!(
        is_active(&pool, "live").await,
        "a claim that has not yet expired must stay active"
    );
}

/// The worker runs on a timer, so it re-processes the same rows repeatedly. It
/// must be idempotent rather than, say, flipping state each pass.
#[serial]
#[tokio::test]
async fn expiry_is_idempotent_across_repeated_runs() {
    let pool = setup_test_db().await;

    insert_claim(&pool, "expired", "claim-atom-1", Duration::hours(-1)).await;
    insert_claim(&pool, "live", "claim-atom-2", Duration::hours(1)).await;

    let worker = ClaimsExpiryWorker::new(pool.clone());
    for run in 1..=3 {
        worker
            .run_expiry_check()
            .await
            .unwrap_or_else(|e| panic!("expiry run {run} failed: {e}"));

        assert!(
            !is_active(&pool, "expired").await,
            "run {run}: expired claim must stay deactivated"
        );
        assert!(
            is_active(&pool, "live").await,
            "run {run}: live claim must stay active"
        );
    }
}

#[serial]
#[tokio::test]
async fn expiry_succeeds_when_there_are_no_claims() {
    let pool = setup_test_db().await;

    ClaimsExpiryWorker::new(pool)
        .run_expiry_check()
        .await
        .expect("expiry check on an empty claims table must not error");
}
