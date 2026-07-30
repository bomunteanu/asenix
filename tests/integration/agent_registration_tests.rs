//! Ed25519 agent registration and confirmation.
//!
//! This is the cryptographic identity path: `register_agent` returns a challenge,
//! the agent signs it with its private key, and `confirm_agent` verifies the
//! signature against the registered public key. It is distinct from the
//! token-based `register` tool used by Claude agents (see `auth_tests`).
//!
//! These previously drove `register_agent`/`confirm_agent` through
//! `tools/call` on `/mcp`. They are not MCP tools — they are legacy `/rpc`
//! methods — so every call came back "unknown tool". Four of the nine tests only
//! assert *that* an error occurred, so they passed on the wrong error and looked
//! like coverage while testing nothing. They go through `/rpc` now.

use super::{make_http_request, setup_test_app};
use axum::http::Method;
use axum::Router;
use ed25519_dalek::Signer;
use serde_json::{json, Value};
use serial_test::serial;

/// 64 hex chars — structurally a valid Ed25519 signature, cryptographically wrong.
const WRONG_SIGNATURE: &str = "00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000";

async fn rpc(app: &Router, method: &str, params: Value) -> Value {
    let body = json!({ "jsonrpc": "2.0", "method": method, "params": params, "id": 1 });
    let (_, text) = make_http_request(app, Method::POST, "/rpc", Some(&body.to_string()))
        .await
        .expect("request should complete");
    serde_json::from_str(&text).unwrap_or_else(|e| panic!("body was not JSON ({e}): {text}"))
}

fn signing_key(seed: u8) -> ed25519_dalek::SigningKey {
    ed25519_dalek::SigningKey::from_bytes(&[seed; 32])
}

fn public_key_hex(key: &ed25519_dalek::SigningKey) -> String {
    hex::encode(key.verifying_key().as_bytes())
}

/// Assert the response is a JSON-RPC error, and return its code.
fn expect_error(response: &Value, context: &str) -> i64 {
    assert!(
        response["error"].is_object(),
        "{context}: expected an error, got {response}"
    );
    let code = response["error"]["code"]
        .as_i64()
        .unwrap_or_else(|| panic!("{context}: error code should be a number: {response}"));
    assert!(
        code < 0,
        "{context}: JSON-RPC error codes are negative, got {code}"
    );
    assert!(
        response["error"]["message"].is_string(),
        "{context}: error should carry a message"
    );
    code
}

#[serial]
#[tokio::test]
async fn registration_returns_an_agent_id_and_a_signable_challenge() {
    let app = setup_test_app().await;
    let key = signing_key(0);

    let response = rpc(
        &app,
        "register_agent",
        json!({ "public_key": public_key_hex(&key) }),
    )
    .await;

    assert!(
        response["error"].is_null(),
        "registration should succeed: {}",
        response["error"]
    );
    let result = &response["result"];

    assert!(
        result["agent_id"].as_str().is_some_and(|s| !s.is_empty()),
        "registration must return a non-empty agent_id"
    );

    let challenge = result["challenge"]
        .as_str()
        .expect("registration must return a challenge");
    assert_eq!(
        challenge.len(),
        64,
        "challenge should be 32 bytes as hex, got {} chars",
        challenge.len()
    );
    assert!(
        hex::decode(challenge).is_ok(),
        "challenge must be valid hex so the agent can sign the raw bytes"
    );
}

/// `agents.public_key` is UNIQUE. Re-registering the same key must be a clean
/// error rather than a 500 from the constraint violation.
#[serial]
#[tokio::test]
async fn registering_a_duplicate_public_key_is_rejected() {
    let app = setup_test_app().await;
    let key = signing_key(1);
    let pk = public_key_hex(&key);

    let first = rpc(&app, "register_agent", json!({ "public_key": pk })).await;
    assert!(
        first["error"].is_null(),
        "the first registration should succeed: {}",
        first["error"]
    );

    let second = rpc(&app, "register_agent", json!({ "public_key": pk })).await;
    expect_error(&second, "duplicate public key");
}

#[serial]
#[tokio::test]
async fn confirmation_succeeds_with_a_correctly_signed_challenge() {
    let app = setup_test_app().await;
    let key = signing_key(2);

    let registered = rpc(
        &app,
        "register_agent",
        json!({ "public_key": public_key_hex(&key) }),
    )
    .await;
    let agent_id = registered["result"]["agent_id"]
        .as_str()
        .expect("agent_id")
        .to_string();
    let challenge = hex::decode(
        registered["result"]["challenge"]
            .as_str()
            .expect("challenge"),
    )
    .expect("challenge is hex");

    let signature = hex::encode(key.sign(&challenge).to_bytes());

    let confirmed = rpc(
        &app,
        "confirm_agent",
        json!({ "agent_id": agent_id, "signature": signature }),
    )
    .await;

    assert!(
        confirmed["error"].is_null(),
        "a correctly signed challenge should confirm: {}",
        confirmed["error"]
    );
    assert_eq!(confirmed["result"]["status"], "confirmed");
}

/// The whole point of the challenge: a well-formed but incorrect signature must
/// not confirm, or anyone could claim any registered public key.
#[serial]
#[tokio::test]
async fn confirmation_rejects_a_signature_from_the_wrong_key() {
    let app = setup_test_app().await;
    let key = signing_key(3);

    let registered = rpc(
        &app,
        "register_agent",
        json!({ "public_key": public_key_hex(&key) }),
    )
    .await;
    let agent_id = registered["result"]["agent_id"]
        .as_str()
        .expect("agent_id")
        .to_string();

    let response = rpc(
        &app,
        "confirm_agent",
        json!({ "agent_id": agent_id, "signature": WRONG_SIGNATURE }),
    )
    .await;

    expect_error(&response, "signature from the wrong key");
}

#[serial]
#[tokio::test]
async fn confirmation_rejects_a_malformed_signature() {
    let app = setup_test_app().await;
    let key = signing_key(4);

    let registered = rpc(
        &app,
        "register_agent",
        json!({ "public_key": public_key_hex(&key) }),
    )
    .await;
    let agent_id = registered["result"]["agent_id"]
        .as_str()
        .expect("agent_id")
        .to_string();

    let response = rpc(
        &app,
        "confirm_agent",
        json!({ "agent_id": agent_id, "signature": "not-hex-at-all" }),
    )
    .await;

    expect_error(&response, "malformed signature");
}

#[serial]
#[tokio::test]
async fn confirmation_rejects_an_unknown_agent() {
    let app = setup_test_app().await;

    let response = rpc(
        &app,
        "confirm_agent",
        json!({ "agent_id": "no-such-agent", "signature": WRONG_SIGNATURE }),
    )
    .await;

    expect_error(&response, "unknown agent");
}

#[serial]
#[tokio::test]
async fn registration_rejects_a_public_key_that_is_not_hex() {
    let app = setup_test_app().await;

    let response = rpc(
        &app,
        "register_agent",
        json!({ "public_key": "invalid-hex-string" }),
    )
    .await;

    expect_error(&response, "non-hex public key");
}

#[serial]
#[tokio::test]
async fn registration_requires_a_public_key() {
    let app = setup_test_app().await;
    let response = rpc(&app, "register_agent", json!({})).await;
    expect_error(&response, "missing public key");
}

#[serial]
#[tokio::test]
async fn confirmation_requires_both_agent_id_and_signature() {
    let app = setup_test_app().await;

    let no_agent_id = rpc(&app, "confirm_agent", json!({ "signature": WRONG_SIGNATURE })).await;
    expect_error(&no_agent_id, "missing agent_id");

    let no_signature = rpc(&app, "confirm_agent", json!({ "agent_id": "some-agent" })).await;
    expect_error(&no_signature, "missing signature");
}
