//! JSON-RPC envelope handling on `/rpc`.
//!
//! These cover the layer *before* any handler runs: malformed bodies, a missing
//! `jsonrpc` field, batch arrays, unknown methods. Getting these wrong breaks
//! every client at once, and the failure looks like "the tool call did nothing"
//! rather than a clear error.
//!
//! Ported from the former `tests/unit/mcp_dispatch_tests.rs`. The assertions were
//! sound; its `setup_test_app()` was not — it built a `Config` with `database`,
//! `embedding` and `rate_limit` sections that never existed in that shape, and
//! routed to an `api::mcp` module that does not exist. It lives here now so it can
//! use the suite's shared router instead of standing up a second one.

use super::{make_http_request, setup_test_app};
use axum::http::{Method, StatusCode};
use serde_json::{json, Value};
use serial_test::serial;

/// POST a raw body to `/rpc` and parse the response as JSON.
async fn post_rpc(body: &str) -> (StatusCode, Value) {
    let app = setup_test_app().await;
    let (status, text) = make_http_request(&app, Method::POST, "/rpc", Some(body))
        .await
        .expect("request should complete");
    let parsed: Value =
        serde_json::from_str(&text).unwrap_or_else(|e| panic!("body was not JSON ({e}): {text}"));
    (status, parsed)
}

#[serial]
#[tokio::test]
async fn unknown_method_returns_method_not_found() {
    let (_, body) = post_rpc(
        &json!({
            "jsonrpc": "2.0",
            "method": "no_such_method",
            "params": {},
            "id": 1
        })
        .to_string(),
    )
    .await;

    assert_eq!(body["jsonrpc"], "2.0");
    assert_eq!(body["id"], 1, "the request id must be echoed back");
    assert_eq!(body["error"]["code"], -32601);
    assert!(
        body["error"]["message"]
            .as_str()
            .unwrap_or_default()
            .contains("no_such_method"),
        "the error should name the method that was not found: {}",
        body["error"]["message"]
    );
    assert!(body["result"].is_null());
}

#[serial]
#[tokio::test]
async fn missing_jsonrpc_field_is_an_invalid_request() {
    let (status, body) = post_rpc(
        &json!({
            "method": "search_atoms",
            "params": {},
            "id": 1
        })
        .to_string(),
    )
    .await;

    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["error"]["code"], -32600);
    assert_eq!(body["error"]["message"], "Invalid Request");
    assert!(body["result"].is_null());
}

#[serial]
#[tokio::test]
async fn wrong_jsonrpc_version_is_rejected() {
    let (_, body) = post_rpc(
        &json!({
            "jsonrpc": "1.0",
            "method": "search_atoms",
            "params": {},
            "id": 7
        })
        .to_string(),
    )
    .await;

    assert_eq!(body["error"]["code"], -32600);
    assert_eq!(body["error"]["message"], "Invalid JSON-RPC version");
}

#[serial]
#[tokio::test]
async fn malformed_json_is_a_parse_error() {
    let (status, body) = post_rpc("{ invalid json").await;

    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["error"]["code"], -32700);
    assert_eq!(body["error"]["message"], "Parse error");
    assert!(body["result"].is_null());
}

/// Batches are explicitly refused rather than silently processing only the first
/// entry, which would drop work without telling the caller.
#[serial]
#[tokio::test]
async fn batch_requests_are_refused() {
    let (_, body) = post_rpc(
        &json!([
            { "jsonrpc": "2.0", "method": "search_atoms", "params": {}, "id": 1 },
            { "jsonrpc": "2.0", "method": "search_atoms", "params": {}, "id": 2 }
        ])
        .to_string(),
    )
    .await;

    assert_eq!(body["error"]["code"], -32700);
    assert_eq!(body["error"]["message"], "Batch requests not supported");
    assert!(body["result"].is_null());
}

/// Every error envelope carries a request_id and timestamp, so a failure seen by
/// an agent can be matched to a line in the hub log.
#[serial]
#[tokio::test]
async fn error_envelopes_carry_request_id_and_timestamp() {
    let (_, body) = post_rpc(
        &json!({
            "jsonrpc": "2.0",
            "method": "no_such_method",
            "params": {},
            "id": 1
        })
        .to_string(),
    )
    .await;

    let data = &body["error"]["data"];
    assert!(
        data["request_id"].as_str().is_some_and(|s| !s.is_empty()),
        "error data should include a non-empty request_id: {data}"
    );
    assert!(
        data["timestamp"].as_str().is_some_and(|s| !s.is_empty()),
        "error data should include a timestamp: {data}"
    );
}

/// A string id must round-trip as a string — JSON-RPC allows either, and coercing
/// it to a number would break correlation on the client.
#[serial]
#[tokio::test]
async fn string_request_ids_round_trip() {
    let (_, body) = post_rpc(
        &json!({
            "jsonrpc": "2.0",
            "method": "no_such_method",
            "params": {},
            "id": "req-abc"
        })
        .to_string(),
    )
    .await;

    assert_eq!(body["id"], "req-abc");
}
