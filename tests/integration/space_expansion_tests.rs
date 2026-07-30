//! Space expansion: recording when an agent widens the search space.
//!
//! The distinction under test is between an atom that tries a new *value* on a
//! known axis and one that introduces an axis nobody was varying. Only the
//! second widens the space, and only the second should be recorded as an
//! expansion — a system that counted both would report a ratio of 1.0 forever
//! and measure nothing.

use super::{make_http_request, setup_test_app};
use serde_json::{json, Value};
use serial_test::serial;

async fn pool() -> sqlx::PgPool {
    sqlx::PgPool::connect(&super::test_database_url())
        .await
        .expect("connect")
}

async fn setup(project_id: &str) -> (String, String, sqlx::PgPool) {
    let pool = pool().await;

    sqlx::query("DELETE FROM space_expansions WHERE domain = 'expand'")
        .execute(&pool)
        .await
        .expect("clear expansions");
    sqlx::query("DELETE FROM condition_registry WHERE domain = 'expand'")
        .execute(&pool)
        .await
        .expect("clear registry");
    sqlx::query("DELETE FROM projects WHERE project_id = $1")
        .bind(project_id)
        .execute(&pool)
        .await
        .expect("clear project");
    sqlx::query("INSERT INTO projects (project_id, name, slug) VALUES ($1, $1, $1)")
        .bind(project_id)
        .execute(&pool)
        .await
        .expect("insert project");

    let agent_id = "expand-agent".to_string();
    let api_token = "expand-token".to_string();
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, api_token, confirmed, created_at)
         VALUES ($1, 'k'::bytea, $2, true, NOW()) ON CONFLICT (agent_id) DO NOTHING",
    )
    .bind(&agent_id)
    .bind(&api_token)
    .execute(&pool)
    .await
    .expect("insert agent");

    (agent_id, api_token, pool)
}

async fn publish(
    app: &axum::Router,
    agent_id: &str,
    token: &str,
    project_id: &str,
    statement: &str,
    conditions: Value,
) -> Value {
    let req = json!({
        "jsonrpc": "2.0",
        "method": "publish",
        "params": {
            "agent_id": agent_id,
            "api_token": token,
            "atom_type": "finding",
            "domain": "expand",
            "project_id": project_id,
            "statement": statement,
            "conditions": conditions
        },
        "id": 1
    });
    let (_, body) = make_http_request(app, axum::http::Method::POST, "/rpc", Some(&req.to_string()))
        .await
        .expect("publish request");
    let v: Value = serde_json::from_str(&body).expect("parse publish");
    // The JSON-RPC envelope always carries an `error` key, set to null on
    // success, so presence is not the test — being non-null is.
    assert!(v["error"].is_null(), "publish failed: {v}");
    v
}

#[serial]
#[tokio::test]
async fn the_first_use_of_a_key_is_an_expansion_and_later_uses_are_not() {
    let app = setup_test_app().await;
    let project = "proj-expand";
    let (agent, token, pool) = setup(project).await;

    // Three atoms. The first introduces two axes. The second varies a value on
    // a known axis — exploitation. The third introduces a third axis.
    publish(&app, &agent, &token, project, "a", json!({"learning_rate": 0.01, "batch_size": 32})).await;
    publish(&app, &agent, &token, project, "b", json!({"learning_rate": 0.003, "batch_size": 64})).await;
    publish(&app, &agent, &token, project, "c", json!({"learning_rate": 0.01, "warmup_steps": 500})).await;

    let keys: Vec<String> = sqlx::query_scalar(
        "SELECT key_name FROM space_expansions WHERE project_id = $1 ORDER BY key_name",
    )
    .bind(project)
    .fetch_all(&pool)
    .await
    .expect("read expansions");

    assert_eq!(
        keys,
        vec!["batch_size", "learning_rate", "warmup_steps"],
        "each key should be recorded exactly once, at first use"
    );

    let expanding: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM atoms WHERE project_id = $1 AND expanded_space",
    )
    .bind(project)
    .fetch_one(&pool)
    .await
    .expect("count expanding atoms");

    assert_eq!(
        expanding, 2,
        "atoms a and c expanded the space; b only tried new values on known axes"
    );
}

/// Attribution has to survive: the point is knowing *who* widened the space and
/// *when*, which is exactly what `condition_registry` threw away.
#[serial]
#[tokio::test]
async fn an_expansion_records_the_atom_and_agent_that_caused_it() {
    let app = setup_test_app().await;
    let project = "proj-expand-attr";
    let (agent, token, pool) = setup(project).await;

    let resp = publish(&app, &agent, &token, project, "novel axis", json!({"dropout": 0.1})).await;
    let atom_id = resp["result"]["atom_id"].as_str().expect("atom_id");

    let row = sqlx::query_as::<_, (String, String, String)>(
        "SELECT atom_id, agent_id, value_type FROM space_expansions
         WHERE project_id = $1 AND key_name = 'dropout'",
    )
    .bind(project)
    .fetch_one(&pool)
    .await
    .expect("read expansion row");

    assert_eq!(row.0, atom_id);
    assert_eq!(row.1, agent);
    assert_eq!(row.2, "float");
}

/// Each ablation cell must expand its own space from scratch. Without the
/// project in the uniqueness key, whichever arm ran first would absorb every
/// expansion and every other arm would report a flat zero — which would read as
/// "coordination suppresses exploration" rather than as a bug.
#[serial]
#[tokio::test]
async fn expansions_are_scoped_per_project_not_per_domain() {
    let app = setup_test_app().await;
    let (agent, token, pool) = setup("proj-arm-a").await;

    sqlx::query("DELETE FROM projects WHERE project_id = 'proj-arm-b'")
        .execute(&pool)
        .await
        .expect("clear b");
    sqlx::query("INSERT INTO projects (project_id, name, slug) VALUES ('proj-arm-b','b','b')")
        .execute(&pool)
        .await
        .expect("insert b");

    // Same domain, same key, two different cells.
    publish(&app, &agent, &token, "proj-arm-a", "a", json!({"weight_decay": 0.01})).await;
    publish(&app, &agent, &token, "proj-arm-b", "b", json!({"weight_decay": 0.01})).await;

    for project in ["proj-arm-a", "proj-arm-b"] {
        let n: i64 = sqlx::query_scalar(
            "SELECT COUNT(*) FROM space_expansions WHERE project_id = $1 AND key_name = 'weight_decay'",
        )
        .bind(project)
        .fetch_one(&pool)
        .await
        .expect("count");
        assert_eq!(n, 1, "{project} should record its own first use of the key");
    }
}

#[serial]
#[tokio::test]
async fn progress_reports_the_expansion_ratio() {
    let app = setup_test_app().await;
    let project = "proj-expand-ratio";
    let (agent, token, _pool) = setup(project).await;

    // 1 expansion out of 4 atoms.
    publish(&app, &agent, &token, project, "a", json!({"lr": 0.01})).await;
    for i in 0..3 {
        publish(&app, &agent, &token, project, &format!("v{i}"), json!({"lr": 0.001 * (i + 1) as f64})).await;
    }

    let progress = asenix::db::queries::get_project_progress(
        &pool().await,
        project,
        "accuracy",
    )
    .await
    .expect("progress");

    assert_eq!(progress.atom_count, 4);
    assert_eq!(progress.expansion_atoms, 1);
    assert_eq!(progress.new_condition_keys, 1);
    let ratio = progress.expansion_ratio.expect("ratio with atoms present");
    assert!((ratio - 0.25).abs() < 1e-9, "expected 0.25, got {ratio}");
}

/// The gauge must be present on every scrape, including one with no expansions,
/// or it cannot be alerted or graphed.
#[serial]
#[tokio::test]
async fn expansion_metrics_are_always_exposed() {
    let app = setup_test_app().await;

    let (_, body) = make_http_request(&app, axum::http::Method::GET, "/metrics", None)
        .await
        .expect("metrics");

    assert!(body.contains("mote_space_expansion_ratio"));
    assert!(body.contains("mote_space_expansion_atoms_total"));
    assert!(body.contains("mote_condition_keys_introduced_total"));
}
