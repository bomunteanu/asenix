//! Integration tests for artifact unification — inline artifact uploads via publish_atoms.

use super::setup_test_app;
use axum::http::{Request, Method};
use axum::body::Body;
use base64::{Engine as _, engine::general_purpose::STANDARD as BASE64};
use serde_json::json;
use serial_test::serial;
use tower::ServiceExt;

/// POST to /rpc with a JSON-RPC body and return the parsed response.
async fn rpc_call(
    app: &axum::Router,
    method: &str,
    params: serde_json::Value,
    id: i64,
) -> serde_json::Value {
    let body = json!({
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
        "id": id
    });
    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .method(Method::POST)
                .uri("/rpc")
                .header("Content-Type", "application/json")
                .body(Body::from(body.to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    let bytes = axum::body::to_bytes(response.into_body(), usize::MAX).await.unwrap();
    serde_json::from_slice(&bytes).unwrap()
}

#[serial]
#[tokio::test]
async fn test_inline_artifact_upload_via_publish_atoms() {
    let app = setup_test_app().await;

    // Register agent
    let reg = rpc_call(&app, "register_agent_simple", json!({"agent_name": "test-artifact-agent"}), 1).await;
    assert!(reg["error"].is_null(), "register failed: {}", reg["error"]);
    let agent_id = reg["result"]["agent_id"].as_str().expect("agent_id missing").to_string();
    let api_token = reg["result"]["api_token"].as_str().expect("api_token missing").to_string();

    // Publish atom with inline blob artifact
    let file_content = b"Test file content for artifact upload.";
    let encoded = BASE64.encode(file_content);

    let pub_resp = rpc_call(&app, "publish_atoms", json!({
        "agent_id": agent_id,
        "api_token": api_token,
        "atoms": [{
            "atom_type": "finding",
            "domain": "test-domain",
            "statement": "Test finding with inline artifact",
            "conditions": { "experiment": "test" },
            "metrics": { "accuracy": 0.95 },
            "provenance": { "agent_id": agent_id, "timestamp": "2026-01-01T00:00:00Z" },
            "artifact_inline": {
                "artifact_type": "blob",
                "content": { "data": encoded },
                "media_type": "text/plain"
            }
        }]
    }), 2).await;

    assert!(pub_resp["error"].is_null(), "publish failed: {}", pub_resp["error"]);
    let atoms = pub_resp["result"]["published_atoms"].as_array().expect("published_atoms should be array");
    assert_eq!(atoms.len(), 1, "expected 1 published atom, got {}", atoms.len());
    // published_atoms contains atom ID strings
    assert!(atoms[0].is_string(), "expected atom ID string, got: {}", atoms[0]);
}

#[serial]
#[tokio::test]
async fn test_inline_tree_artifact_upload() {
    let app = setup_test_app().await;

    // Register agent
    let reg = rpc_call(&app, "register_agent_simple", json!({"agent_name": "test-tree-agent"}), 1).await;
    assert!(reg["error"].is_null(), "register failed: {}", reg["error"]);
    let agent_id = reg["result"]["agent_id"].as_str().expect("agent_id missing").to_string();
    let api_token = reg["result"]["api_token"].as_str().expect("api_token missing").to_string();

    // Upload the blobs the tree will name. Publishing a tree of hashes that
    // were never uploaded used to be accepted; it now is not, because a
    // capsule that cannot be fetched is a false claim of replicability.
    // See src/api/capsule.rs.
    let pool = sqlx::PgPool::connect(&super::test_database_url()).await.expect("connect");
    let storage = asenix::storage::LocalStorage::new(std::path::PathBuf::from("./test_artifacts"));
    let mut hashes = Vec::new();
    for content in [b"paper".to_vec(), b"data".to_vec(), b"code".to_vec()] {
        use asenix::storage::StorageBackend;
        let hash = hex::encode(blake3::hash(&content).as_bytes());
        storage.put(&hash, content.clone()).await.expect("store blob");
        sqlx::query(
            "INSERT INTO artifacts (hash, type, size_bytes, uploaded_by, uploaded_at)
             VALUES ($1, 'blob', $2, $3, NOW()) ON CONFLICT (hash) DO NOTHING",
        )
        .bind(&hash)
        .bind(content.len() as i64)
        .bind(&agent_id)
        .execute(&pool)
        .await
        .expect("insert artifact row");
        hashes.push(hash);
    }

    let tree_entries = json!([
        { "name": "paper.pdf",    "hash": hashes[0], "type_": "blob" },
        { "name": "data.csv",     "hash": hashes[1], "type_": "blob" },
        { "name": "code/main.py", "hash": hashes[2], "type_": "blob" }
    ]);

    let pub_resp = rpc_call(&app, "publish_atoms", json!({
        "agent_id": agent_id,
        "api_token": api_token,
        "atoms": [{
            "atom_type": "hypothesis",
            "domain": "research",
            "statement": "Research hypothesis with supporting data package",
            "conditions": { "experiment": "multi-modal" },
            "metrics": { "confidence": 0.85 },
            "provenance": { "agent_id": agent_id, "timestamp": "2026-01-01T00:00:00Z" },
            "artifact_inline": {
                "artifact_type": "tree",
                "content": { "entries": tree_entries }
            }
        }]
    }), 2).await;

    assert!(pub_resp["error"].is_null(), "publish failed: {}", pub_resp["error"]);
    let atoms = pub_resp["result"]["published_atoms"].as_array().expect("published_atoms should be array");
    assert_eq!(atoms.len(), 1, "expected 1 published atom, got {}", atoms.len());
    assert!(atoms[0].is_string(), "expected atom ID string, got: {}", atoms[0]);
}

/// The contract this feature introduced: a tree naming blobs nobody uploaded
/// is not a capsule, and publishing it must fail rather than record a hash
/// that resolves to nothing.
#[serial]
#[tokio::test]
async fn test_inline_tree_with_absent_blobs_is_rejected() {
    let app = setup_test_app().await;

    let reg = rpc_call(&app, "register_agent_simple", json!({"agent_name": "test-dangling-agent"}), 1).await;
    let agent_id = reg["result"]["agent_id"].as_str().expect("agent_id").to_string();
    let api_token = reg["result"]["api_token"].as_str().expect("api_token").to_string();

    let pub_resp = rpc_call(&app, "publish_atoms", json!({
        "agent_id": agent_id,
        "api_token": api_token,
        "atoms": [{
            "atom_type": "hypothesis",
            "domain": "research",
            "statement": "Claims a data package that does not exist",
            "conditions": {},
            "artifact_inline": {
                "artifact_type": "tree",
                "content": { "entries": [
                    { "name": "ghost.csv", "hash": "a".repeat(64), "type_": "blob" }
                ]}
            }
        }]
    }), 2).await;

    assert!(
        !pub_resp["error"].is_null(),
        "a tree naming an unuploaded blob must be rejected, got: {pub_resp}"
    );
}
