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

// ---------------------------------------------------------------------------
// Stage-0 repairs: candidate population, sampling, leaderboard, claims, floor
// ---------------------------------------------------------------------------

async fn test_pool() -> sqlx::PgPool {
    sqlx::PgPool::connect(&super::test_database_url())
        .await
        .expect("connect")
}

async fn insert_project(pool: &sqlx::PgPool, project_id: &str, mode: &str, metric: &str, goal: &str) {
    sqlx::query(
        "INSERT INTO projects (project_id, name, slug, survey_mode, objective_metric, objective_goal)
         VALUES ($1, $1, $1, $2, $3, $4)
         ON CONFLICT (project_id) DO UPDATE
           SET survey_mode = $2, objective_metric = $3, objective_goal = $4",
    )
    .bind(project_id)
    .bind(mode)
    .bind(metric)
    .bind(goal)
    .execute(pool)
    .await
    .expect("insert project");
}

async fn insert_agent(pool: &sqlx::PgPool, agent_id: &str) -> (String, String) {
    let token = format!("token-{agent_id}");
    // public_key is UNIQUE, so derive it from the id.
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, api_token, confirmed, created_at)
         VALUES ($1, convert_to($1, 'UTF8'), $2, true, NOW()) ON CONFLICT (agent_id) DO NOTHING",
    )
    .bind(agent_id)
    .bind(&token)
    .execute(pool)
    .await
    .expect("insert agent");
    (agent_id.to_string(), token)
}

/// Insert an atom with explicit pheromones, metrics and creation order.
#[allow(clippy::too_many_arguments)]
async fn insert_atom_at(
    pool: &sqlx::PgPool,
    project_id: &str,
    domain: &str,
    atom_id: &str,
    author: &str,
    order: i32,
    attraction: f32,
    novelty: f32,
    repulsion: f32,
    disagreement: f32,
    metrics: Option<Value>,
) {
    sqlx::query(
        "INSERT INTO atoms (
            atom_id, type, domain, project_id, statement, conditions, metrics,
            author_agent_id, signature,
            ph_attraction, ph_repulsion, ph_novelty, ph_disagreement,
            embedding_status, created_at
         ) VALUES ($1, 'finding', $2, $3, $1, '{}', $4, $5, decode('00','hex'),
                   $6, $7, $8, $9, 'ready',
                   TIMESTAMPTZ '2026-01-01 00:00:00+00' + make_interval(secs => $10))",
    )
    .bind(atom_id)
    .bind(domain)
    .bind(project_id)
    .bind(metrics)
    .bind(author)
    .bind(attraction)
    .bind(repulsion)
    .bind(novelty)
    .bind(disagreement)
    .bind(order as f64)
    .execute(pool)
    .await
    .expect("insert atom");
}

async fn survey_params(app: &axum::Router, params: Value) -> Value {
    let req = json!({ "jsonrpc": "2.0", "method": "survey", "params": params, "id": 1 });
    let (_, body) = make_http_request(app, axum::http::Method::POST, "/rpc", Some(&req.to_string()))
        .await
        .expect("survey request");
    let v: Value = serde_json::from_str(&body).expect("parse survey response");
    assert!(v["error"].is_null(), "survey failed: {v}");
    v
}

fn ids(response: &Value) -> Vec<String> {
    suggestions(response)
        .iter()
        .map(|s| s["atom_id"].as_str().unwrap().to_string())
        .collect()
}

/// Repair 6: the random arm draws uniformly from the whole project, not from a
/// shuffle of the pheromone arm's top 100.
#[serial]
#[tokio::test]
async fn random_arm_samples_the_whole_corpus_uniformly() {
    let app = setup_test_app().await;
    let pool = test_pool().await;
    insert_project(&pool, "proj-uniform", "random", "accuracy", "maximize").await;
    let (author, _) = insert_agent(&pool, "author-uniform").await;

    // Attraction rises with i, so a pheromone top-100 would be atoms 200..299.
    let n = 300;
    for i in 0..n {
        insert_atom_at(&pool, "proj-uniform", "uni", &format!("u-{i:03}"), &author, i, i as f32, 1.0, 0.0, 0.0, None).await;
    }

    let mut counts = std::collections::HashMap::<String, usize>::new();
    let mut picks = 0usize;
    // test_config caps each agent at 100 calls an hour.
    for a in 0..4 {
        let (agent, token) = insert_agent(&pool, &format!("reader-uniform-{a}")).await;
        for s in 0..100u64 {
            let r = survey_params(&app, json!({
                "agent_id": agent, "api_token": token, "domain": "uni",
                "project_id": "proj-uniform", "limit": 10, "seed": a * 1000 + s,
            })).await;
            assert_eq!(r["result"]["candidate_count"], n);
            for sug in suggestions(&r) {
                let p = sug["probability"].as_f64().unwrap();
                assert!((p - 1.0 / n as f64).abs() < 1e-12, "single-draw probability must be 1/N");
                *counts.entry(sug["atom_id"].as_str().unwrap().to_string()).or_default() += 1;
                picks += 1;
            }
        }
    }

    assert_eq!(counts.len(), n as usize, "every atom in the project must be reachable");
    let expected = picks as f64 / n as f64;
    let chi2: f64 = counts.values().map(|&c| (c as f64 - expected).powi(2) / expected).sum();
    // 299 degrees of freedom: mean 299, sd ~24.5. Six sd of headroom.
    assert!(chi2 < 446.0, "picks are not uniform: chi2={chi2:.1}");
    let low: usize = (0..200).map(|i| counts[&format!("u-{i:03}")]).sum();
    let share = low as f64 / picks as f64;
    assert!((share - 2.0 / 3.0).abs() < 0.05, "atoms outside a pheromone top-100 got {share:.3} of picks");
}

/// Repair 6 and the survey seed: the same seed reproduces the same draw, and
/// the random arm has no seen-penalty, so the same agent gets the same answer.
#[serial]
#[tokio::test]
async fn seeded_surveys_are_reproducible() {
    let app = setup_test_app().await;
    let pool = test_pool().await;
    insert_project(&pool, "proj-seed-r", "random", "accuracy", "maximize").await;
    insert_project(&pool, "proj-seed-p", "pheromone", "accuracy", "maximize").await;
    let (author, _) = insert_agent(&pool, "author-seed").await;
    for i in 0..30 {
        insert_atom_at(&pool, "proj-seed-r", "seed", &format!("r-{i}"), &author, i, i as f32 * 0.1, 1.0, 0.0, 0.0, None).await;
        insert_atom_at(&pool, "proj-seed-p", "seed", &format!("p-{i}"), &author, i, i as f32 * 0.1, 1.0, 0.0, 0.0, None).await;
    }
    let (a1, t1) = insert_agent(&pool, "reader-seed-1").await;
    let (a2, t2) = insert_agent(&pool, "reader-seed-2").await;

    let params = |agent: &str, token: &str, project: &str, seed: u64| json!({
        "agent_id": agent, "api_token": token, "domain": "seed",
        "project_id": project, "limit": 8, "temperature": 1.0, "seed": seed,
    });

    // Random arm: same agent twice — no seen-penalty to perturb the second draw.
    let r1 = survey_params(&app, params(&a1, &t1, "proj-seed-r", 11)).await;
    let r2 = survey_params(&app, params(&a1, &t1, "proj-seed-r", 11)).await;
    assert_eq!(ids(&r1), ids(&r2));
    let r3 = survey_params(&app, params(&a1, &t1, "proj-seed-r", 12)).await;
    assert_ne!(ids(&r1), ids(&r3), "a different seed should give a different draw");

    // Pheromone arm: two fresh agents (the seen-penalty is per agent).
    let p1 = survey_params(&app, params(&a1, &t1, "proj-seed-p", 5)).await;
    let p2 = survey_params(&app, params(&a2, &t2, "proj-seed-p", 5)).await;
    assert_eq!(ids(&p1), ids(&p2));
    let probs = |r: &Value| suggestions(r).iter().map(|s| s["probability"].as_f64().unwrap()).collect::<Vec<_>>();
    assert_eq!(probs(&p1), probs(&p2));
    assert_eq!(p1["result"]["candidate_count"], 30);
}

/// Repair 5: probabilities depend on scores only through their standardised
/// logs, so multiplying every score by 100 changes nothing.
#[serial]
#[tokio::test]
async fn pheromone_sampling_is_invariant_to_score_scale() {
    let app = setup_test_app().await;
    let pool = test_pool().await;
    insert_project(&pool, "proj-scale-1", "pheromone", "accuracy", "maximize").await;
    insert_project(&pool, "proj-scale-100", "pheromone", "accuracy", "maximize").await;
    let (author, _) = insert_agent(&pool, "author-scale").await;
    // Attraction 0, so score = novelty x floor: novelty scales the score exactly.
    for k in 0..20 {
        let nov = 0.004 * (k + 1) as f32;
        insert_atom_at(&pool, "proj-scale-1", "scale", &format!("s1-{k:02}"), &author, k, 0.0, nov, 0.0, 0.0, None).await;
        insert_atom_at(&pool, "proj-scale-100", "scale", &format!("s100-{k:02}"), &author, k, 0.0, nov * 100.0, 0.0, 0.0, None).await;
    }
    let (a1, t1) = insert_agent(&pool, "reader-scale-1").await;
    let (a2, t2) = insert_agent(&pool, "reader-scale-2").await;
    let survey = |agent: String, token: String, project: &'static str| {
        let app = app.clone();
        async move {
            survey_params(&app, json!({
                "agent_id": agent, "api_token": token, "domain": "scale",
                "project_id": project, "limit": 10, "temperature": 1.0, "seed": 99,
            })).await
        }
    };
    let small = survey(a1, t1, "proj-scale-1").await;
    let large = survey(a2, t2, "proj-scale-100").await;

    let order = |r: &Value| ids(r).iter().map(|id| id.rsplit('-').next().unwrap().to_string()).collect::<Vec<_>>();
    assert_eq!(order(&small), order(&large), "same seed, scores x100: the draw must not change");
    for (a, b) in suggestions(&small).iter().zip(suggestions(&large)) {
        let (pa, pb) = (a["probability"].as_f64().unwrap(), b["probability"].as_f64().unwrap());
        assert!((pa - pb).abs() < 1e-6, "probabilities differ: {pa} vs {pb}");
    }
}

/// Repair 3 plus score consistency: unboosted atoms score novelty x floor, and
/// the SQL score is exactly `suggestion_score`.
#[serial]
#[tokio::test]
async fn zero_attraction_atoms_rank_by_novelty_and_sql_matches_suggestion_score() {
    let app = setup_test_app().await;
    let pool = test_pool().await;
    insert_project(&pool, "proj-floor", "pheromone", "accuracy", "maximize").await;
    let (author, _) = insert_agent(&pool, "author-floor").await;
    insert_atom_at(&pool, "proj-floor", "floor", "f-dense", &author, 0, 0.0, 0.2, 0.0, 0.0, None).await;
    insert_atom_at(&pool, "proj-floor", "floor", "f-sparse", &author, 1, 0.0, 1.0, 0.0, 0.0, None).await;
    insert_atom_at(&pool, "proj-floor", "floor", "f-mid", &author, 2, 0.0, 0.5, 0.0, 0.0, None).await;
    insert_atom_at(&pool, "proj-floor", "floor", "f-mixed", &author, 3, 0.7, 0.3, 1.5, 0.4, None).await;
    sqlx::query(
        "INSERT INTO claims (claim_id, atom_id, agent_id, active, expires_at)
         VALUES ('floor-claim', 'f-mixed', $1, true, NOW() + INTERVAL '10 minutes')",
    )
    .bind(&author)
    .execute(&pool)
    .await
    .unwrap();

    let (agent, token) = insert_agent(&pool, "reader-floor").await;
    let r = survey_params(&app, json!({
        "agent_id": agent, "api_token": token, "domain": "floor",
        "project_id": "proj-floor", "limit": 10, "temperature": 0.0,
    })).await;

    let floor = super::test_config().pheromone.attraction_floor;
    for s in suggestions(&r) {
        let p = &s["pheromone"];
        let claims = if s["atom_id"] == "f-mixed" { 1 } else { 0 };
        let expected = asenix::domain::pheromone::suggestion_score(
            p["attraction"].as_f64().unwrap(),
            p["repulsion"].as_f64().unwrap(),
            p["novelty"].as_f64().unwrap(),
            p["disagreement"].as_f64().unwrap(),
            claims,
            floor,
        );
        let got = s["score"].as_f64().unwrap();
        assert!(got > 0.0, "{} scored zero", s["atom_id"]);
        assert!((got - expected).abs() < 1e-6 * expected.max(1.0), "{}: sql {got} vs rust {expected}", s["atom_id"]);
        assert!(s["probability"].is_null(), "T=0 is deterministic");
    }
    let zero_attraction: Vec<String> = ids(&r).into_iter().filter(|id| id != "f-mixed").collect();
    assert_eq!(zero_attraction, vec!["f-sparse", "f-mid", "f-dense"]);
}

/// Repair 5: deterministic top-k is taken after the seen-penalty. It used to
/// return the fetch order, so an agent at T=0 was shown the same atoms forever.
#[serial]
#[tokio::test]
async fn deterministic_survey_applies_the_seen_penalty() {
    let app = setup_test_app().await;
    let (project_id, agent_id, token) = seed_arm("pheromone", 10).await;

    let first = survey(&app, &project_id, &agent_id, &token).await;
    assert_eq!(ids(&first)[0], "pheromone-atom-9");

    // Atoms 5..9 are now seen (x0.3): atom 4 (score 5.05) beats atom 9 (10.05 x 0.3).
    let second = survey(&app, &project_id, &agent_id, &token).await;
    assert_eq!(ids(&second)[0], "pheromone-atom-4");
}

/// Claims damp the score only while they are active *and* unexpired.
#[serial]
#[tokio::test]
async fn expired_claims_do_not_damp_the_score() {
    let app = setup_test_app().await;
    let pool = test_pool().await;
    insert_project(&pool, "proj-claims", "pheromone", "accuracy", "maximize").await;
    let (author, _) = insert_agent(&pool, "author-claims").await;
    insert_atom_at(&pool, "proj-claims", "claims", "c-a", &author, 0, 1.0, 1.0, 0.0, 0.0, None).await;
    insert_atom_at(&pool, "proj-claims", "claims", "c-b", &author, 1, 1.0, 1.0, 0.0, 0.0, None).await;
    // Expired but never swept: `active` is still true.
    sqlx::query(
        "INSERT INTO claims (claim_id, atom_id, agent_id, active, expires_at)
         VALUES ('stale', 'c-a', $1, true, NOW() - INTERVAL '1 minute')",
    )
    .bind(&author)
    .execute(&pool)
    .await
    .unwrap();

    let read = |name: &'static str| {
        let app = app.clone();
        let pool = pool.clone();
        async move {
            let (agent, token) = insert_agent(&pool, name).await;
            survey_params(&app, json!({
                "agent_id": agent, "api_token": token, "domain": "claims",
                "project_id": "proj-claims", "limit": 2, "temperature": 0.0,
            })).await
        }
    };
    let score_of = |r: &Value, id: &str| suggestions(r).iter()
        .find(|s| s["atom_id"] == id).unwrap()["score"].as_f64().unwrap();

    let r = read("reader-claims-1").await;
    assert!((score_of(&r, "c-a") - score_of(&r, "c-b")).abs() < 1e-9, "an expired claim still damped: {r}");

    sqlx::query(
        "INSERT INTO claims (claim_id, atom_id, agent_id, active, expires_at)
         VALUES ('live', 'c-b', $1, true, NOW() + INTERVAL '10 minutes')",
    )
    .bind(&author)
    .execute(&pool)
    .await
    .unwrap();
    let r = read("reader-claims-2").await;
    assert!((score_of(&r, "c-b") - score_of(&r, "c-a") / 2.0).abs() < 1e-9, "a live claim must halve the score: {r}");
}

/// Repair 7: the leaderboard is the top `limit` atoms by the oriented
/// objective, among atoms that report it, newest first on ties, with no
/// seen-penalty and no sampling.
#[serial]
#[tokio::test]
async fn leaderboard_returns_top_k_by_the_oriented_objective() {
    let app = setup_test_app().await;
    let pool = test_pool().await;
    insert_project(&pool, "proj-lb-max", "leaderboard", "score", "maximize").await;
    insert_project(&pool, "proj-lb-min", "leaderboard", "loss", "minimize").await;
    let (author, _) = insert_agent(&pool, "author-lb").await;

    let max_values = [Some(0.5), Some(0.9), Some(0.7), Some(0.9), None, Some(0.1)];
    for (i, v) in max_values.iter().enumerate() {
        // Pheromones favour the worst atoms, to show they are ignored.
        let metrics = v.map(|v| if i == 2 {
            json!([{"name": "score", "value": v, "direction": "maximize"}]) // array shape
        } else {
            json!({"score": v, "side": 100.0 - v})
        });
        insert_atom_at(&pool, "proj-lb-max", "lb", &format!("m-{i}"), &author, i as i32, 10.0 - i as f32, 1.0, 0.0, 0.0, metrics).await;
    }
    for (i, v) in [0.5, 0.2, 0.8].iter().enumerate() {
        insert_atom_at(&pool, "proj-lb-min", "lb", &format!("n-{i}"), &author, i as i32, 0.0, 1.0, 0.0, 0.0, Some(json!({"loss": v}))).await;
    }
    let (agent, token) = insert_agent(&pool, "reader-lb").await;
    let lb = |project: &'static str, limit: i64| {
        let app = app.clone();
        let (agent, token) = (agent.clone(), token.clone());
        async move {
            survey_params(&app, json!({
                "agent_id": agent, "api_token": token, "domain": "lb",
                "project_id": project, "limit": limit,
            })).await
        }
    };

    let r = lb("proj-lb-max", 3).await;
    assert_eq!(r["result"]["survey_mode"], "leaderboard");
    assert_eq!(ids(&r), vec!["m-3", "m-1", "m-2"], "0.9 tie goes to the newer atom");
    assert_eq!(r["result"]["candidate_count"], 5, "the atom without the objective is not a candidate");
    assert!(suggestions(&r).iter().all(|s| s["probability"].is_null()));

    // Same agent again: no seen-penalty, so the answer does not move.
    let again = lb("proj-lb-max", 3).await;
    assert_eq!(ids(&again), ids(&r));

    let r = lb("proj-lb-min", 3).await;
    assert_eq!(ids(&r), vec!["n-1", "n-0", "n-2"], "minimise: lowest loss first");
}

/// Migration 020: `leaderboard` is a storable arm; typos still are not.
#[serial]
#[tokio::test]
async fn the_database_accepts_the_leaderboard_arm() {
    let _app = setup_test_app().await;
    let pool = test_pool().await;
    sqlx::query("DELETE FROM projects WHERE project_id = 'p-lb-ok'").execute(&pool).await.unwrap();
    sqlx::query(
        "INSERT INTO projects (project_id, name, slug, survey_mode) VALUES ('p-lb-ok','l','lb-ok','leaderboard')",
    )
    .execute(&pool)
    .await
    .expect("leaderboard must satisfy the CHECK constraint");
    let bad = sqlx::query(
        "INSERT INTO projects (project_id, name, slug, survey_mode) VALUES ('p-lb-bad','l','lb-bad','leaderbord')",
    )
    .execute(&pool)
    .await;
    assert!(bad.is_err());
}
