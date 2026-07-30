//! The ablation's independent variable: `survey` behaving differently per arm.
//!
//! These are the tests that decide whether the sweep measures anything. If
//! `independent` quietly returns suggestions, or `random` quietly returns the
//! pheromone ranking, the experiment produces a null result that looks like
//! evidence rather than a bug.

use super::{make_http_request, setup_test_app};
use serial_test::serial;
use serde_json::{json, Value};

/// Insert a project in a given arm plus `n` atoms with a spread of pheromone
/// values, and return (project_id, agent_id, api_token).
async fn seed_arm(arm: &str, n: usize) -> (String, String, String) {
    let pool = sqlx::PgPool::connect(&super::test_database_url())
        .await
        .expect("connect");

    let project_id = format!("proj-{}", arm);
    sqlx::query(
        "INSERT INTO projects (project_id, name, slug, survey_mode)
         VALUES ($1, $1, $1, $2)
         ON CONFLICT (project_id) DO UPDATE SET survey_mode = $2",
    )
    .bind(&project_id)
    .bind(arm)
    .execute(&pool)
    .await
    .expect("insert project");

    let agent_id = format!("agent-{}", arm);
    let api_token = format!("token-{}", arm);
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, api_token, confirmed, created_at)
         VALUES ($1, 'k'::bytea, $2, true, NOW()) ON CONFLICT (agent_id) DO NOTHING",
    )
    .bind(&agent_id)
    .bind(&api_token)
    .execute(&pool)
    .await
    .expect("insert agent");

    // Pheromone values increase with i, so the pheromone arm has a strict
    // preference order and the random arm has something to scramble.
    for i in 0..n {
        sqlx::query(
            "INSERT INTO atoms (
                atom_id, type, domain, project_id, statement, conditions,
                author_agent_id, signature,
                ph_attraction, ph_repulsion, ph_novelty, ph_disagreement,
                embedding_status
             ) VALUES ($1, 'finding', 'ablation', $2, $3, '{}', $4,
                       decode('00','hex'), $5, 0, 1.0, 0, 'ready')",
        )
        .bind(format!("{}-atom-{}", arm, i))
        .bind(&project_id)
        .bind(format!("Finding number {}", i))
        .bind(&agent_id)
        .bind((i + 1) as f32)
        .execute(&pool)
        .await
        .expect("insert atom");
    }

    (project_id, agent_id, api_token)
}

async fn survey(app: &axum::Router, project_id: &str, agent_id: &str, token: &str) -> Value {
    let req = json!({
        "jsonrpc": "2.0",
        "method": "survey",
        "params": {
            "agent_id": agent_id,
            "api_token": token,
            "domain": "ablation",
            "project_id": project_id,
            "temperature": 0.0,
            "limit": 5
        },
        "id": 1
    });
    let (_, body) = make_http_request(
        app,
        axum::http::Method::POST,
        "/rpc",
        Some(&req.to_string()),
    )
    .await
    .expect("survey request");
    serde_json::from_str(&body).expect("parse survey response")
}

fn suggestions(response: &Value) -> &Vec<Value> {
    response["result"]["suggestions"]
        .as_array()
        .unwrap_or_else(|| panic!("no suggestions array in {response}"))
}

/// The no-coordination floor has to actually be a floor.
#[serial]
#[tokio::test]
async fn independent_arm_returns_nothing() {
    let app = setup_test_app().await;
    let (project_id, agent_id, token) = seed_arm("independent", 10).await;

    let response = survey(&app, &project_id, &agent_id, &token).await;

    assert!(
        suggestions(&response).is_empty(),
        "the independent arm must sever discovery entirely, got: {response}"
    );
    assert_eq!(response["result"]["survey_mode"], "independent");
}

/// The treatment arm must still rank by pheromone.
#[serial]
#[tokio::test]
async fn pheromone_arm_ranks_by_attraction() {
    let app = setup_test_app().await;
    let (project_id, agent_id, token) = seed_arm("pheromone", 10).await;

    let response = survey(&app, &project_id, &agent_id, &token).await;
    let got = suggestions(&response);

    assert!(!got.is_empty(), "the pheromone arm must return suggestions");
    assert_eq!(response["result"]["survey_mode"], "pheromone");

    // Attraction was seeded increasing, so at temperature 0 the highest-index
    // atom must come first.
    assert_eq!(
        got[0]["atom_id"].as_str().unwrap(),
        "pheromone-atom-9",
        "top suggestion should be the highest-attraction atom"
    );

    let scores: Vec<f64> = got.iter().map(|s| s["score"].as_f64().unwrap_or(0.0)).collect();
    assert!(
        scores.windows(2).all(|w| w[0] >= w[1]),
        "pheromone suggestions must be in descending score order, got {scores:?}"
    );
}

/// The random arm keeps the corpus and drops the ranking. If it returned the
/// same order as the pheromone arm it would be a second treatment cell.
#[serial]
#[tokio::test]
async fn random_arm_returns_atoms_but_not_the_pheromone_order() {
    let app = setup_test_app().await;
    let (project_id, agent_id, token) = seed_arm("random", 40).await;

    let response = survey(&app, &project_id, &agent_id, &token).await;
    let got = suggestions(&response);

    assert!(
        !got.is_empty(),
        "the random arm must still share the corpus — only the ranking is removed"
    );
    assert_eq!(response["result"]["survey_mode"], "random");

    // With 40 atoms, the chance that a uniform sample happens to lead with the
    // single highest-attraction atom is 1/40, so a repeated hit means the arm
    // is not actually randomising. Three tries makes a false alarm ~1 in 64000.
    let mut saw_non_top = false;
    for _ in 0..3 {
        let r = survey(&app, &project_id, &agent_id, &token).await;
        let s = suggestions(&r);
        if s.first().and_then(|a| a["atom_id"].as_str()) != Some("random-atom-39") {
            saw_non_top = true;
            break;
        }
    }
    assert!(
        saw_non_top,
        "the random arm kept returning the top-attraction atom first — it is still ranking"
    );
}

/// A project with no arm set behaves exactly as it did before the column
/// existed, so adding the ablation cannot have changed any existing run.
#[serial]
#[tokio::test]
async fn projects_default_to_the_pheromone_arm() {
    let app = setup_test_app().await;
    let pool = sqlx::PgPool::connect(&super::test_database_url())
        .await
        .expect("connect");

    // setup_test_app truncates atoms and agents but not projects, so this row
    // survives between runs and a plain INSERT would conflict on the second.
    sqlx::query("DELETE FROM projects WHERE project_id = 'p-default'")
        .execute(&pool)
        .await
        .expect("clear project");
    sqlx::query(
        "INSERT INTO projects (project_id, name, slug) VALUES ('p-default','d','d')",
    )
    .execute(&pool)
    .await
    .expect("insert project");

    let mode: String =
        sqlx::query_scalar("SELECT survey_mode FROM projects WHERE project_id = 'p-default'")
            .fetch_one(&pool)
            .await
            .expect("read survey_mode");

    assert_eq!(mode, "pheromone");
    drop(app);
}

/// An unparseable arm must be impossible to store.
#[serial]
#[tokio::test]
async fn the_database_rejects_an_unknown_arm() {
    let _app = setup_test_app().await;
    let pool = sqlx::PgPool::connect(&super::test_database_url())
        .await
        .expect("connect");

    let result = sqlx::query(
        "INSERT INTO projects (project_id, name, slug, survey_mode)
         VALUES ('p-bad','b','b','pheremone')",
    )
    .execute(&pool)
    .await;

    assert!(
        result.is_err(),
        "a typo'd arm must be rejected by the CHECK constraint, not silently stored"
    );
}

// ---------------------------------------------------------------------------
// Surrogate arm
//
// EI ranks by predicted improvement in the units of the objective, so unlike
// the pheromone product it can be checked against a known ground truth: seed a
// corpus whose objective varies with position and assert the survey leads with
// the promising region.
// ---------------------------------------------------------------------------

/// Seed a project in the `surrogate` arm with atoms whose objective value is
/// controlled per atom, and whose embeddings put them at known distances.
async fn seed_surrogate(goal: &str) -> (String, String, String, sqlx::PgPool) {
    let pool = sqlx::PgPool::connect(&super::test_database_url())
        .await
        .expect("connect");

    let project_id = "proj-surrogate".to_string();
    sqlx::query(
        "INSERT INTO projects (project_id, name, slug, survey_mode, objective_metric, objective_goal)
         VALUES ($1, $1, $1, 'surrogate', 'accuracy', $2)
         ON CONFLICT (project_id) DO UPDATE
           SET survey_mode = 'surrogate', objective_goal = $2",
    )
    .bind(&project_id)
    .bind(goal)
    .execute(&pool)
    .await
    .expect("insert project");

    let agent_id = "agent-surrogate".to_string();
    let api_token = "token-surrogate".to_string();
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, api_token, confirmed, created_at)
         VALUES ($1, 'k'::bytea, $2, true, NOW()) ON CONFLICT (agent_id) DO NOTHING",
    )
    .bind(&agent_id)
    .bind(&api_token)
    .execute(&pool)
    .await
    .expect("insert agent");

    (project_id, agent_id, api_token, pool)
}

/// A 640-dim unit vector in the plane spanned by axes 0 and 1, at `theta`
/// radians. Cosine distance between two such vectors is 1 - cos(Δtheta), so
/// the geometry is exact rather than approximate.
fn planar_vector(theta: f64) -> pgvector::Vector {
    let mut v = vec![0.0f32; 640];
    v[0] = theta.cos() as f32;
    v[1] = theta.sin() as f32;
    pgvector::Vector::from(v)
}

async fn insert_measured_atom(
    pool: &sqlx::PgPool,
    project_id: &str,
    agent_id: &str,
    atom_id: &str,
    theta: f64,
    accuracy: Option<f64>,
) {
    let metrics = accuracy.map(|a| serde_json::json!({ "accuracy": a }));
    sqlx::query(
        "INSERT INTO atoms (
            atom_id, type, domain, project_id, statement, conditions, metrics,
            author_agent_id, signature,
            ph_attraction, ph_repulsion, ph_novelty, ph_disagreement,
            embedding_status, embedding
         ) VALUES ($1, 'finding', 'surro', $2, $3, '{}', $4, $5,
                   decode('00','hex'), 1.0, 0, 1.0, 0, 'ready', $6)",
    )
    .bind(atom_id)
    .bind(project_id)
    .bind(format!("atom {}", atom_id))
    .bind(metrics)
    .bind(agent_id)
    .bind(planar_vector(theta))
    .execute(pool)
    .await
    .expect("insert atom");
}

async fn survey_surrogate(app: &axum::Router, project_id: &str, agent: &str, token: &str) -> Value {
    let req = json!({
        "jsonrpc": "2.0",
        "method": "survey",
        "params": {
            "agent_id": agent, "api_token": token,
            "domain": "surro", "project_id": project_id,
            // Above the corpus size, so ranking is what is under test rather
            // than which atoms survived truncation.
            "temperature": 0.0, "limit": 50
        },
        "id": 1
    });
    let (_, body) = make_http_request(app, axum::http::Method::POST, "/rpc", Some(&req.to_string()))
        .await
        .expect("survey request");
    serde_json::from_str(&body).expect("parse survey response")
}

#[serial]
#[tokio::test]
async fn surrogate_arm_leads_with_the_high_objective_region() {
    let app = setup_test_app().await;
    let (project_id, agent, token, pool) = seed_surrogate("maximize").await;

    // Two clusters. Around theta=0: high accuracy. Around theta=pi/2: low.
    // Every atom has identical pheromone values, so anything other than a
    // random ordering must be coming from the objective.
    for i in 0..5 {
        let jitter = i as f64 * 0.01;
        insert_measured_atom(&pool, &project_id, &agent, &format!("hi-{i}"), jitter, Some(0.95 + i as f64 * 0.001)).await;
        insert_measured_atom(
            &pool, &project_id, &agent, &format!("lo-{i}"),
            std::f64::consts::FRAC_PI_2 + jitter, Some(0.30),
        ).await;
    }
    // Two unmeasured probes, one in each cluster. These are what an agent would
    // pick up to work on next.
    insert_measured_atom(&pool, &project_id, &agent, "probe-hi", 0.02, None).await;
    insert_measured_atom(&pool, &project_id, &agent, "probe-lo", std::f64::consts::FRAC_PI_2 + 0.02, None).await;

    let response = survey_surrogate(&app, &project_id, &agent, &token).await;
    assert_eq!(response["result"]["survey_mode"], "surrogate");

    let got = suggestions(&response);
    let rank = |id: &str| got.iter().position(|s| s["atom_id"].as_str() == Some(id));

    let hi = rank("probe-hi").expect("probe-hi should be suggested");
    let lo = rank("probe-lo").expect("probe-lo should be suggested");
    assert!(
        hi < lo,
        "the probe in the high-accuracy region should outrank the one in the low region \
         (got hi at {hi}, lo at {lo})"
    );
}

/// The direction trap: a project minimising loss must not have the surrogate
/// confidently steer agents towards the worst region it knows.
#[serial]
#[tokio::test]
async fn surrogate_arm_respects_a_minimisation_objective() {
    let app = setup_test_app().await;
    let (project_id, agent, token, pool) = seed_surrogate("minimize").await;

    // Same geometry, but now *low* values are good.
    for i in 0..5 {
        let jitter = i as f64 * 0.01;
        insert_measured_atom(&pool, &project_id, &agent, &format!("good-{i}"), jitter, Some(0.05)).await;
        insert_measured_atom(
            &pool, &project_id, &agent, &format!("bad-{i}"),
            std::f64::consts::FRAC_PI_2 + jitter, Some(0.90),
        ).await;
    }
    insert_measured_atom(&pool, &project_id, &agent, "probe-good", 0.02, None).await;
    insert_measured_atom(&pool, &project_id, &agent, "probe-bad", std::f64::consts::FRAC_PI_2 + 0.02, None).await;

    let response = survey_surrogate(&app, &project_id, &agent, &token).await;
    let got = suggestions(&response);
    let rank = |id: &str| got.iter().position(|s| s["atom_id"].as_str() == Some(id));

    let good = rank("probe-good").expect("probe-good suggested");
    let bad = rank("probe-bad").expect("probe-bad suggested");
    assert!(
        good < bad,
        "with objective_goal=minimize the low-loss region must rank first \
         (got good at {good}, bad at {bad})"
    );
}

/// Before anything has been measured there is no objective to model. The arm
/// must degrade to the pheromone ordering rather than flattening every score to
/// zero and serving an arbitrary list.
#[serial]
#[tokio::test]
async fn surrogate_arm_falls_back_when_nothing_is_measured() {
    let app = setup_test_app().await;
    let (project_id, agent, token, pool) = seed_surrogate("maximize").await;

    for i in 0..4 {
        insert_measured_atom(&pool, &project_id, &agent, &format!("un-{i}"), i as f64 * 0.3, None).await;
    }

    let response = survey_surrogate(&app, &project_id, &agent, &token).await;
    let got = suggestions(&response);

    assert!(
        !got.is_empty(),
        "an unmeasured corpus must still produce suggestions, got: {response}"
    );
    assert_eq!(response["result"]["survey_mode"], "surrogate");
}
