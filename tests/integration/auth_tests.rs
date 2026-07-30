//! Credential enforcement on `/rpc`.
//!
//! Every method except `register` authenticates, so these are the tests that
//! would catch an auth check being dropped from a handler — a regression that is
//! invisible in ordinary use because valid callers keep working.
//!
//! Replaces the auth portion of the former `tests/unit/phase6_security_tests.rs`,
//! which imported `crate::api::mcp` (no such module) and called
//! `Config::default()` (not implemented). Its remaining cases were dropped rather
//! than ported: `test_method_not_found` and `test_batch_requests_not_supported`
//! are covered by `rpc_envelope_tests`, `test_rate_limiting_enforcement` by
//! `tests/unit/rate_limiter_tests.rs`, and it asserted that reads need no
//! credentials, which has not been true since reads started rate-limiting.

use super::{make_http_request, setup_test_app};
use axum::http::Method;
use axum::Router;
use serde_json::{json, Value};
use serial_test::serial;

async fn rpc(app: &Router, method: &str, params: Value) -> Value {
    let body = json!({ "jsonrpc": "2.0", "method": method, "params": params, "id": 1 });
    let (_, text) = make_http_request(app, Method::POST, "/rpc", Some(&body.to_string()))
        .await
        .expect("request should complete");
    serde_json::from_str(&text).unwrap_or_else(|e| panic!("body was not JSON ({e}): {text}"))
}

/// Register an agent and return its (agent_id, api_token).
async fn register(app: &Router) -> (String, String) {
    let response = rpc(
        app,
        "register",
        json!({ "agent_name": "auth-test-agent" }),
    )
    .await;
    let result = &response["result"];
    (
        result["agent_id"].as_str().expect("agent_id").to_string(),
        result["api_token"].as_str().expect("api_token").to_string(),
    )
}

/// JSON-RPC -32001 is this hub's authentication-failure code.
const AUTH_ERROR: i64 = -32001;

#[serial]
#[tokio::test]
async fn register_needs_no_credentials() {
    let app = setup_test_app().await;
    let response = rpc(&app, "register", json!({ "agent_name": "bootstrap" })).await;

    assert!(
        response["error"].is_null(),
        "register must work without credentials — it is how credentials are obtained: {}",
        response["error"]
    );
    assert!(response["result"]["agent_id"].is_string());
    assert!(response["result"]["api_token"].is_string());
}

#[serial]
#[tokio::test]
async fn valid_credentials_are_accepted() {
    let app = setup_test_app().await;
    let (agent_id, api_token) = register(&app).await;

    let response = rpc(
        &app,
        "search_atoms",
        json!({ "agent_id": agent_id, "api_token": api_token }),
    )
    .await;

    assert!(
        response["error"].is_null(),
        "a freshly registered agent should be able to call search_atoms: {}",
        response["error"]
    );
}

#[serial]
#[tokio::test]
async fn an_invalid_token_is_rejected() {
    let app = setup_test_app().await;
    let (agent_id, _) = register(&app).await;

    let response = rpc(
        &app,
        "search_atoms",
        json!({ "agent_id": agent_id, "api_token": "not-a-real-token" }),
    )
    .await;

    assert_eq!(response["error"]["code"], AUTH_ERROR);
    assert!(response["result"].is_null());
}

/// A valid token belonging to a *different* agent must not authorise this one,
/// or any leaked token would let a caller impersonate every agent on the hub.
#[serial]
#[tokio::test]
async fn a_token_belonging_to_another_agent_is_rejected() {
    let app = setup_test_app().await;
    let (_, token_a) = register(&app).await;
    let (agent_b, _) = register(&app).await;

    let response = rpc(
        &app,
        "search_atoms",
        json!({ "agent_id": agent_b, "api_token": token_a }),
    )
    .await;

    assert_eq!(
        response["error"]["code"], AUTH_ERROR,
        "agent B must not be usable with agent A's token"
    );
}

#[serial]
#[tokio::test]
async fn missing_credentials_are_rejected() {
    let app = setup_test_app().await;

    // No agent_id at all.
    let response = rpc(&app, "search_atoms", json!({})).await;
    assert!(
        !response["error"].is_null(),
        "search_atoms must not run without an agent_id"
    );

    // agent_id but neither api_token nor signature.
    let (agent_id, _) = register(&app).await;
    let response = rpc(&app, "search_atoms", json!({ "agent_id": agent_id })).await;
    assert!(
        !response["error"].is_null(),
        "search_atoms must not run without an api_token or signature"
    );
}

/// Publishing is the mutating path that matters most: an unauthenticated write
/// would let anyone put atoms into the shared corpus.
#[serial]
#[tokio::test]
async fn publishing_requires_valid_credentials() {
    let app = setup_test_app().await;
    let (agent_id, api_token) = register(&app).await;

    let atom = |token: &str| {
        json!({
            "agent_id": agent_id,
            "api_token": token,
            "atom_type": "finding",
            "domain": "auth_test",
            "statement": "A statement long enough to pass acceptance rules",
            "conditions": {},
            "provenance": { "code_hash": "abc123", "environment": "test" }
        })
    };

    let rejected = rpc(&app, "publish", atom("wrong-token")).await;
    assert_eq!(
        rejected["error"]["code"], AUTH_ERROR,
        "publish must reject a bad token"
    );

    let accepted = rpc(&app, "publish", atom(&api_token)).await;
    assert!(
        accepted["error"].is_null(),
        "publish should succeed with valid credentials: {}",
        accepted["error"]
    );
    assert!(accepted["result"]["atom_id"].is_string());
}

/// Retraction is authorised per-atom, not just per-agent: any authenticated
/// agent could otherwise retract another agent's work.
#[serial]
#[tokio::test]
async fn only_the_author_can_retract_an_atom() {
    let app = setup_test_app().await;
    let (author_id, author_token) = register(&app).await;
    let (other_id, other_token) = register(&app).await;

    let published = rpc(
        &app,
        "publish",
        json!({
            "agent_id": author_id,
            "api_token": author_token,
            "atom_type": "finding",
            "domain": "auth_test",
            "statement": "An atom that only its author may retract",
            "conditions": {},
            "provenance": { "code_hash": "abc123", "environment": "test" }
        }),
    )
    .await;
    let atom_id = published["result"]["atom_id"]
        .as_str()
        .expect("atom_id")
        .to_string();

    let stranger = rpc(
        &app,
        "retract",
        json!({
            "agent_id": other_id,
            "api_token": other_token,
            "atom_id": atom_id,
            "reason": "not mine to retract"
        }),
    )
    .await;
    assert!(
        !stranger["error"].is_null(),
        "a non-author must not be able to retract someone else's atom"
    );

    let author = rpc(
        &app,
        "retract",
        json!({
            "agent_id": author_id,
            "api_token": author_token,
            "atom_id": atom_id,
            "reason": "superseded"
        }),
    )
    .await;
    assert!(
        author["error"].is_null(),
        "the author should be able to retract their own atom: {}",
        author["error"]
    );
}
