//! Artifact HTTP endpoints: PUT/GET/HEAD, metadata, tree listing, path resolution.
//!
//! Complements `integration/artifact_processing_tests.rs`, which exercises the
//! storage layer beneath these routes rather than the routes themselves.
//!
//! The previous version of this file never ran. Its `setup_test_app` restated a
//! `Config` literal with `HubConfig` fields (`database_url`, `max_blob_size`,
//! `max_storage_per_agent`) that no longer exist, and it uploaded with a bare
//! `x-agent-id` header — uploads have since required a confirmed agent and an
//! Ed25519 signature over the content hash, so every PUT would have 400'd. It now
//! registers a real signing agent, which also lets it assert that unsigned and
//! wrongly-signed uploads are refused.

use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use ed25519_dalek::{Signer, SigningKey};
use serde_json::json;
use serial_test::serial;
use tower::ServiceExt;

use asenix::api::artifacts::*;
use asenix::state::AppState;
use asenix::storage::LocalStorage;

const AGENT_ID: &str = "artifact-test-agent";

/// A router plus the key the test agent uploads with.
struct Harness {
    app: axum::Router,
    key: SigningKey,
}

impl Harness {
    /// `X-Signature` is an Ed25519 signature over the hex hash string.
    fn sign(&self, hash: &str) -> String {
        hex::encode(self.key.sign(hash.as_bytes()).to_bytes())
    }

    fn put(&self, hash: &str, artifact_type: &str, body: Vec<u8>) -> Request<Body> {
        Request::builder()
            .method("PUT")
            .uri(format!("/artifacts/{}", hash))
            .header("content-type", "application/octet-stream")
            .header("x-artifact-type", artifact_type)
            .header("x-agent-id", AGENT_ID)
            .header("x-signature", self.sign(hash))
            .body(Body::from(body))
            .unwrap()
    }

    async fn status_of(&self, request: Request<Body>) -> StatusCode {
        self.app.clone().oneshot(request).await.unwrap().status()
    }

    async fn get(&self, path: String) -> axum::response::Response {
        self.app
            .clone()
            .oneshot(
                Request::builder()
                    .method("GET")
                    .uri(path)
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap()
    }

    async fn upload_blob(&self, data: &[u8]) -> String {
        let hash = blake3::hash(data).to_hex().to_string();
        let status = self.status_of(self.put(&hash, "blob", data.to_vec())).await;
        assert_eq!(status, StatusCode::OK, "blob upload should succeed");
        hash
    }
}

async fn setup() -> Harness {
    let temp_dir = std::env::temp_dir().join("asenix_artifact_tests");
    tokio::fs::create_dir_all(&temp_dir).await.unwrap();
    let storage = std::sync::Arc::new(LocalStorage::new(temp_dir.clone()));

    let mut config = crate::test_config();
    config.hub.artifact_storage_path = temp_dir.to_string_lossy().to_string();
    config.hub.max_artifact_blob_bytes = 1024 * 1024; // 1MB
    config.hub.max_artifact_storage_per_agent_bytes = 10 * 1024 * 1024; // 10MB

    let database_url = std::env::var("DATABASE_URL").unwrap_or_else(|_| {
        "postgres://asenix:asenix_password@localhost:5432/asenix_test".to_string()
    });
    crate::assert_disposable_database(&database_url);
    let pool = sqlx::PgPool::connect(&database_url)
        .await
        .expect("Failed to connect to test database");

    sqlx::query("TRUNCATE TABLE artifacts CASCADE")
        .execute(&pool)
        .await
        .expect("truncate artifacts");

    // A confirmed agent whose public key the upload signature is checked against.
    let key = SigningKey::from_bytes(&[7u8; 32]);
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, confirmed, created_at)
         VALUES ($1, $2, true, NOW())
         ON CONFLICT (agent_id) DO UPDATE SET public_key = EXCLUDED.public_key, confirmed = true",
    )
    .bind(AGENT_ID)
    .bind(key.verifying_key().as_bytes().to_vec())
    .execute(&pool)
    .await
    .expect("insert signing agent");

    let (embedding_tx, _embedding_rx) = tokio::sync::mpsc::channel::<String>(100);
    let state = AppState::new(
        pool,
        std::sync::Arc::new(config),
        tokio::sync::broadcast::channel(100).0,
        storage,
        embedding_tx,
    )
    .await
    .unwrap();

    let app = axum::Router::new()
        .route("/artifacts/:hash", axum::routing::put(put_artifact))
        .route("/artifacts/:hash", axum::routing::get(get_artifact))
        .route("/artifacts/:hash", axum::routing::head(head_artifact))
        .route("/artifacts/:hash/meta", axum::routing::get(get_artifact_metadata))
        .route("/artifacts/:hash/ls", axum::routing::get(list_artifact_tree))
        .route(
            "/artifacts/:hash/resolve/*path",
            axum::routing::get(resolve_artifact_path),
        )
        .with_state(std::sync::Arc::new(state));

    Harness { app, key }
}

// ---------------------------------------------------------------------------
// Upload
// ---------------------------------------------------------------------------

#[serial]
#[tokio::test]
async fn a_signed_blob_uploads() {
    let h = setup().await;
    h.upload_blob(b"Hello, World!").await;
}

/// Content addressing only holds if the server recomputes the hash. Trusting the
/// URL would let a caller store arbitrary bytes under any address.
#[serial]
#[tokio::test]
async fn a_body_that_does_not_match_the_hash_is_rejected() {
    let h = setup().await;
    let hash = blake3::hash(b"the declared content").to_hex().to_string();

    let status = h
        .status_of(h.put(&hash, "blob", b"entirely different bytes".to_vec()))
        .await;

    assert_eq!(status, StatusCode::BAD_REQUEST);
}

#[serial]
#[tokio::test]
async fn an_unsigned_upload_is_refused() {
    let h = setup().await;
    let data = b"unsigned";
    let hash = blake3::hash(data).to_hex().to_string();

    let request = Request::builder()
        .method("PUT")
        .uri(format!("/artifacts/{}", hash))
        .header("x-artifact-type", "blob")
        .header("x-agent-id", AGENT_ID)
        .body(Body::from(data.to_vec()))
        .unwrap();

    assert_eq!(h.status_of(request).await, StatusCode::UNAUTHORIZED);
}

#[serial]
#[tokio::test]
async fn an_upload_signed_by_the_wrong_key_is_refused() {
    let h = setup().await;
    let data = b"wrongly signed";
    let hash = blake3::hash(data).to_hex().to_string();

    let impostor = SigningKey::from_bytes(&[9u8; 32]);
    let request = Request::builder()
        .method("PUT")
        .uri(format!("/artifacts/{}", hash))
        .header("x-artifact-type", "blob")
        .header("x-agent-id", AGENT_ID)
        .header(
            "x-signature",
            hex::encode(impostor.sign(hash.as_bytes()).to_bytes()),
        )
        .body(Body::from(data.to_vec()))
        .unwrap();

    assert_eq!(h.status_of(request).await, StatusCode::UNAUTHORIZED);
}

#[serial]
#[tokio::test]
async fn an_upload_from_an_unknown_agent_is_refused() {
    let h = setup().await;
    let data = b"stranger";
    let hash = blake3::hash(data).to_hex().to_string();

    let request = Request::builder()
        .method("PUT")
        .uri(format!("/artifacts/{}", hash))
        .header("x-artifact-type", "blob")
        .header("x-agent-id", "no-such-agent")
        .header("x-signature", h.sign(&hash))
        .body(Body::from(data.to_vec()))
        .unwrap();

    assert_eq!(h.status_of(request).await, StatusCode::UNAUTHORIZED);
}

#[serial]
#[tokio::test]
async fn an_upload_without_an_artifact_type_is_rejected() {
    let h = setup().await;
    let data = b"typeless";
    let hash = blake3::hash(data).to_hex().to_string();

    let request = Request::builder()
        .method("PUT")
        .uri(format!("/artifacts/{}", hash))
        .header("x-agent-id", AGENT_ID)
        .header("x-signature", h.sign(&hash))
        .body(Body::from(data.to_vec()))
        .unwrap();

    assert_eq!(h.status_of(request).await, StatusCode::BAD_REQUEST);
}

#[serial]
#[tokio::test]
async fn re_uploading_the_same_artifact_is_idempotent() {
    let h = setup().await;
    let data = b"uploaded twice";
    let hash = h.upload_blob(data).await;

    let response = h
        .app
        .clone()
        .oneshot(h.put(&hash, "blob", data.to_vec()))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);

    let body = axum::body::to_bytes(response.into_body(), usize::MAX)
        .await
        .unwrap();
    let json: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(
        json["status"], "exists",
        "a repeat upload should report the artifact already exists"
    );
}

// ---------------------------------------------------------------------------
// Retrieval
// ---------------------------------------------------------------------------

#[serial]
#[tokio::test]
async fn an_uploaded_blob_reads_back_byte_for_byte() {
    let h = setup().await;
    let data = b"Hello, World!";
    let hash = h.upload_blob(data).await;

    let response = h.get(format!("/artifacts/{}", hash)).await;
    assert_eq!(response.status(), StatusCode::OK);

    let body = axum::body::to_bytes(response.into_body(), usize::MAX)
        .await
        .unwrap();
    assert_eq!(body.as_ref(), data.as_slice());
}

#[serial]
#[tokio::test]
async fn head_reports_presence() {
    let h = setup().await;
    let hash = h.upload_blob(b"present").await;

    let status = h
        .status_of(
            Request::builder()
                .method("HEAD")
                .uri(format!("/artifacts/{}", hash))
                .body(Body::empty())
                .unwrap(),
        )
        .await;

    assert_eq!(status, StatusCode::OK);
}

#[serial]
#[tokio::test]
async fn a_missing_artifact_is_a_404() {
    let h = setup().await;
    let absent = blake3::hash(b"never uploaded").to_hex().to_string();

    let response = h.get(format!("/artifacts/{}", absent)).await;
    assert_eq!(response.status(), StatusCode::NOT_FOUND);
}

#[serial]
#[tokio::test]
async fn metadata_reports_size_and_uploader() {
    let h = setup().await;
    let data = b"metadata subject";
    let hash = h.upload_blob(data).await;

    let response = h.get(format!("/artifacts/{}/meta", hash)).await;
    assert_eq!(response.status(), StatusCode::OK);

    let body = axum::body::to_bytes(response.into_body(), usize::MAX)
        .await
        .unwrap();
    let meta: serde_json::Value = serde_json::from_slice(&body).unwrap();

    assert_eq!(meta["hash"], hash);
    assert_eq!(meta["size_bytes"], data.len() as i64);
    assert_eq!(meta["uploaded_by"], AGENT_ID);
}

// ---------------------------------------------------------------------------
// Trees
// ---------------------------------------------------------------------------

/// A tree is a JSON array of `{name, hash, type}` entries, stored under the hash
/// of that manifest.
async fn upload_tree(h: &Harness, entries: serde_json::Value) -> String {
    let manifest = serde_json::to_vec(&entries).unwrap();
    let hash = blake3::hash(&manifest).to_hex().to_string();
    let status = h.status_of(h.put(&hash, "tree", manifest)).await;
    assert_eq!(status, StatusCode::OK, "tree upload should succeed");
    hash
}

#[serial]
#[tokio::test]
async fn a_tree_manifest_uploads_and_lists_its_entries() {
    let h = setup().await;
    let blob = h.upload_blob(b"file contents").await;

    let tree = upload_tree(
        &h,
        json!([{ "name": "results.txt", "hash": blob, "type": "blob" }]),
    )
    .await;

    let response = h.get(format!("/artifacts/{}/ls", tree)).await;
    assert_eq!(response.status(), StatusCode::OK);

    let body = axum::body::to_bytes(response.into_body(), usize::MAX)
        .await
        .unwrap();
    let listing: serde_json::Value = serde_json::from_slice(&body).unwrap();
    let text = listing.to_string();
    assert!(
        text.contains("results.txt"),
        "listing should name the entry: {text}"
    );
}

#[serial]
#[tokio::test]
async fn a_path_inside_a_tree_resolves() {
    let h = setup().await;
    let blob = h.upload_blob(b"resolved contents").await;
    let tree = upload_tree(
        &h,
        json!([{ "name": "results.txt", "hash": blob, "type": "blob" }]),
    )
    .await;

    let response = h
        .get(format!("/artifacts/{}/resolve/results.txt", tree))
        .await;
    assert_eq!(response.status(), StatusCode::OK);
}

#[serial]
#[tokio::test]
async fn a_malformed_tree_manifest_is_rejected() {
    let h = setup().await;

    // Entries must carry name, hash and type; this one omits hash and type.
    let manifest = serde_json::to_vec(&json!([{ "name": "orphan.txt" }])).unwrap();
    let hash = blake3::hash(&manifest).to_hex().to_string();

    assert_eq!(
        h.status_of(h.put(&hash, "tree", manifest)).await,
        StatusCode::BAD_REQUEST
    );
}
