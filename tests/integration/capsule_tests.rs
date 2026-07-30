//! Executable capsules: the artifact tree that produced a finding.
//!
//! The behaviour under test is that a capsule is a *verified* claim. Before
//! this, `artifact_tree_hash` was a free-text field — an atom could advertise
//! provenance that did not exist, and nothing would notice until someone tried
//! to replicate it.

use super::{make_http_request, setup_test_app};
use asenix::api::capsule::verify_capsule;
use asenix::storage::{LocalStorage, StorageBackend};
use serde_json::json;
use serial_test::serial;
use std::sync::Arc;

const ARTIFACT_DIR: &str = "./test_artifacts";

fn storage() -> Arc<LocalStorage> {
    Arc::new(LocalStorage::new(std::path::PathBuf::from(ARTIFACT_DIR)))
}

async fn pool() -> sqlx::PgPool {
    sqlx::PgPool::connect(&super::test_database_url())
        .await
        .expect("connect")
}

async fn agent(pool: &sqlx::PgPool, id: &str) {
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, confirmed, created_at)
         VALUES ($1, 'k'::bytea, true, NOW()) ON CONFLICT (agent_id) DO NOTHING",
    )
    .bind(id)
    .execute(pool)
    .await
    .expect("insert agent");
}

/// Write a blob to both the store and the artifacts table, as a real upload
/// through PUT /artifacts/:hash would.
async fn put_blob(pool: &sqlx::PgPool, content: &[u8], uploader: &str) -> String {
    let hash = hex::encode(blake3::hash(content).as_bytes());
    storage().put(&hash, content.to_vec()).await.expect("store blob");
    sqlx::query(
        "INSERT INTO artifacts (hash, type, size_bytes, uploaded_by, uploaded_at)
         VALUES ($1, 'blob', $2, $3, NOW()) ON CONFLICT (hash) DO NOTHING",
    )
    .bind(&hash)
    .bind(content.len() as i64)
    .bind(uploader)
    .execute(pool)
    .await
    .expect("insert artifact row");
    hash
}

async fn put_tree(pool: &sqlx::PgPool, entries: &serde_json::Value, uploader: &str) -> String {
    let content = serde_json::to_vec(entries).expect("serialise tree");
    let hash = hex::encode(blake3::hash(&content).as_bytes());
    storage().put(&hash, content.clone()).await.expect("store tree");
    sqlx::query(
        "INSERT INTO artifacts (hash, type, size_bytes, uploaded_by, uploaded_at)
         VALUES ($1, 'tree', $2, $3, NOW()) ON CONFLICT (hash) DO NOTHING",
    )
    .bind(&hash)
    .bind(content.len() as i64)
    .bind(uploader)
    .execute(pool)
    .await
    .expect("insert tree row");
    hash
}

#[serial]
#[tokio::test]
async fn a_complete_tree_verifies_and_counts_its_contents() {
    let _app = setup_test_app().await;
    let pool = pool().await;
    agent(&pool, "cap-agent").await;

    let train = put_blob(&pool, b"print('train')", "cap-agent").await;
    let lock = put_blob(&pool, b"numpy==2.1.0", "cap-agent").await;
    let tree = put_tree(
        &pool,
        &json!([
            {"name": "train.py", "hash": train, "type": "blob"},
            {"name": "env.lock", "hash": lock,  "type": "blob"}
        ]),
        "cap-agent",
    )
    .await;

    let summary = verify_capsule(&pool, &*storage(), &tree)
        .await
        .expect("a fully-uploaded tree must verify");

    assert_eq!(summary.file_count, 2);
    assert_eq!(summary.entries.len(), 2);
    assert!(summary.total_bytes > 0);
}

/// The core failure this feature exists to stop: a hash that names nothing.
#[serial]
#[tokio::test]
async fn a_hash_that_was_never_uploaded_is_rejected() {
    let _app = setup_test_app().await;
    let pool = pool().await;

    let fabricated = "b".repeat(64);
    let err = verify_capsule(&pool, &*storage(), &fabricated)
        .await
        .expect_err("a hash pointing at nothing must not verify");

    assert!(matches!(err, asenix::error::MoteError::Validation(_)));
}

#[serial]
#[tokio::test]
async fn a_non_digest_is_rejected_without_touching_storage() {
    let _app = setup_test_app().await;
    let pool = pool().await;

    for bad in ["", "abc", "not-a-hash", &"z".repeat(64)] {
        assert!(
            verify_capsule(&pool, &*storage(), bad).await.is_err(),
            "{bad:?} should be rejected"
        );
    }
}

/// A manifest whose blobs were never uploaded is the subtle case: the tree
/// itself resolves, so a shallow check would pass it, and the capsule would
/// advertise files it cannot deliver.
#[serial]
#[tokio::test]
async fn a_tree_naming_missing_blobs_is_rejected() {
    let _app = setup_test_app().await;
    let pool = pool().await;
    agent(&pool, "cap-agent").await;

    let real = put_blob(&pool, b"print('train')", "cap-agent").await;
    let never_uploaded = "c".repeat(64);
    let tree = put_tree(
        &pool,
        &json!([
            {"name": "train.py", "hash": real,           "type": "blob"},
            {"name": "data.csv", "hash": never_uploaded, "type": "blob"}
        ]),
        "cap-agent",
    )
    .await;

    let err = verify_capsule(&pool, &*storage(), &tree)
        .await
        .expect_err("a tree naming an absent blob must not verify");

    let msg = format!("{err:?}");
    assert!(
        msg.contains("incomplete"),
        "error should say the capsule is incomplete, got: {msg}"
    );
}

#[serial]
#[tokio::test]
async fn nested_trees_are_resolved_all_the_way_down() {
    let _app = setup_test_app().await;
    let pool = pool().await;
    agent(&pool, "cap-agent").await;

    let inner_blob = put_blob(&pool, b"seed = 42", "cap-agent").await;
    let inner = put_tree(
        &pool,
        &json!([{"name": "config.toml", "hash": inner_blob, "type": "blob"}]),
        "cap-agent",
    )
    .await;
    let top_blob = put_blob(&pool, b"print('go')", "cap-agent").await;
    let top = put_tree(
        &pool,
        &json!([
            {"name": "run.py",  "hash": top_blob, "type": "blob"},
            {"name": "configs", "hash": inner,    "type": "tree"}
        ]),
        "cap-agent",
    )
    .await;

    let summary = verify_capsule(&pool, &*storage(), &top).await.expect("verify");

    assert_eq!(summary.file_count, 2, "blobs at any depth count");
    assert_eq!(summary.entries.len(), 2, "entries are the top level only");
}

/// Publishing with a fabricated hash must fail, not quietly store a lie.
#[serial]
#[tokio::test]
async fn publish_rejects_an_unresolvable_capsule() {
    let app = setup_test_app().await;
    let pool = pool().await;

    // Insert credentials directly rather than going through registration: the
    // behaviour under test is capsule verification, not the register handshake.
    let agent_id = "caps-agent".to_string();
    let api_token = "caps-token".to_string();
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, api_token, confirmed, created_at)
         VALUES ($1, 'k'::bytea, $2, true, NOW()) ON CONFLICT (agent_id) DO NOTHING",
    )
    .bind(&agent_id)
    .bind(&api_token)
    .execute(&pool)
    .await
    .expect("insert agent");

    let (_, body) = make_http_request(
        &app,
        axum::http::Method::POST,
        "/rpc",
        Some(
            &json!({
                "jsonrpc": "2.0",
                "method": "publish",
                "params": {
                    "agent_id": agent_id,
                    "api_token": api_token,
                    "atom_type": "finding",
                    "domain": "caps",
                    "statement": "lr=0.01 reached 99% accuracy",
                    "conditions": {"learning_rate": 0.01},
                    "artifact_tree_hash": "d".repeat(64)
                },
                "id": 2
            })
            .to_string(),
        ),
    )
    .await
    .expect("publish");

    let resp: serde_json::Value = serde_json::from_str(&body).expect("parse publish");
    assert!(
        resp.get("error").is_some(),
        "publish with a dangling capsule must fail, got: {resp}"
    );

    let stored: i64 =
        sqlx::query_scalar("SELECT COUNT(*) FROM atoms WHERE domain = 'caps'")
            .fetch_one(&pool)
            .await
            .expect("count");
    assert_eq!(stored, 0, "the rejected atom must not have been written");
}
