use crate::state::AppState;
use axum::{
    extract::{ConnectInfo, Path, Query, State},
    http::{HeaderMap, StatusCode},
    response::Json,
};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::Row;
use std::net::SocketAddr;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};

#[derive(serde::Serialize)]
pub struct HealthResponse {
    /// "healthy" or "degraded". Degraded means the hub is serving requests but
    /// the numbers it produces cannot be trusted — see `semantic_degraded`.
    pub status: String,
    pub database: String,
    pub graph_nodes: usize,
    pub graph_edges: usize,
    pub embedding_queue_depth: usize,
    /// Current global neighbourhood radius, measured from the corpus.
    pub neighbourhood_radius: f64,
    /// How that radius was arrived at: "measured", "bootstrap", "clamped",
    /// "fixed" or "degraded". A hub still reporting "bootstrap" long after
    /// startup has too few embedded atoms to calibrate; "degraded" means the
    /// corpus contains hash-fallback vectors and no radius measured over it
    /// means anything.
    pub neighbourhood_radius_source: String,
    /// True when the semantic half of the hybrid encoder has fallen back to
    /// hashing statements, in this process or in an earlier one whose atoms are
    /// still in the corpus. Everything derived from cosine distance — pheromone
    /// values, neighbourhoods, novelty, frontier diversity — is meaningless
    /// while this is set.
    pub semantic_degraded: bool,
    /// Detail on the degradation, absent while healthy.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub semantic_degradation: Option<crate::embedding::health::EmbeddingHealthSnapshot>,
    /// Atoms in the corpus embedded with a hash fallback. Non-zero means the
    /// stored vectors are contaminated and those rows need re-embedding.
    pub degraded_atoms: i64,
}

#[derive(Default)]
pub struct Metrics {
    // Counters
    pub publish_requests_accepted: AtomicU64,
    pub publish_requests_rejected: AtomicU64,
    pub publish_requests_queued: AtomicU64,
    pub rate_limit_rejections: AtomicU64,
    pub embedding_jobs_completed: AtomicU64,
    pub embedding_jobs_failed: AtomicU64,
    pub contradictions_detected: AtomicU64,
}

impl Metrics {
    pub async fn format_prometheus(&self, state: &AppState) -> Result<String, sqlx::Error> {
        let mut output = String::new();
        
        // Counters
        output.push_str("# HELP mote_publish_requests_total Total number of publish requests\n");
        output.push_str("# TYPE mote_publish_requests_total counter\n");
        output.push_str(&format!("mote_publish_requests_total{{status=\"accepted\"}} {}\n", 
            self.publish_requests_accepted.load(Ordering::Relaxed)));
        output.push_str(&format!("mote_publish_requests_total{{status=\"rejected\"}} {}\n", 
            self.publish_requests_rejected.load(Ordering::Relaxed)));
        output.push_str(&format!("mote_publish_requests_total{{status=\"queued\"}} {}\n", 
            self.publish_requests_queued.load(Ordering::Relaxed)));
        
        output.push_str("# HELP mote_rate_limit_rejections_total Total number of rate limit rejections\n");
        output.push_str("# TYPE mote_rate_limit_rejections_total counter\n");
        output.push_str(&format!("mote_rate_limit_rejections_total {}\n", 
            self.rate_limit_rejections.load(Ordering::Relaxed)));
        
        output.push_str("# HELP mote_embedding_jobs_total Total number of embedding jobs\n");
        output.push_str("# TYPE mote_embedding_jobs_total counter\n");
        output.push_str(&format!("mote_embedding_jobs_total{{status=\"completed\"}} {}\n", 
            self.embedding_jobs_completed.load(Ordering::Relaxed)));
        output.push_str(&format!("mote_embedding_jobs_total{{status=\"failed\"}} {}\n", 
            self.embedding_jobs_failed.load(Ordering::Relaxed)));
        
        output.push_str("# HELP mote_contradictions_detected_total Total number of contradictions detected\n");
        output.push_str("# TYPE mote_contradictions_detected_total counter\n");
        output.push_str(&format!("mote_contradictions_detected_total {}\n", 
            self.contradictions_detected.load(Ordering::Relaxed)));
        
        // Database gauges
        let atoms_by_type = sqlx::query(
            "SELECT type, lifecycle, domain, COUNT(*) as count 
             FROM atoms WHERE NOT archived GROUP BY type, lifecycle, domain"
        )
        .fetch_all(&state.pool)
        .await?;
        
        output.push_str("# HELP mote_atoms_total Total number of atoms by type, lifecycle, and domain\n");
        output.push_str("# TYPE mote_atoms_total gauge\n");
        for row in atoms_by_type {
            let atom_type: String = row.get("type");
            let lifecycle: String = row.get("lifecycle");
            let domain: String = row.get("domain");
            let count: i64 = row.get("count");
            output.push_str(&format!("mote_atoms_total{{type=\"{}\",lifecycle=\"{}\",domain=\"{}\"}} {}\n", 
                atom_type, lifecycle, domain, count));
        }
        
        let edges_by_type = sqlx::query("SELECT type, COUNT(*) as count FROM edges GROUP BY type")
            .fetch_all(&state.pool)
            .await?;
        
        output.push_str("# HELP mote_edges_total Total number of edges by type\n");
        output.push_str("# TYPE mote_edges_total gauge\n");
        for row in edges_by_type {
            let edge_type: String = row.get("type");
            let count: i64 = row.get("count");
            output.push_str(&format!("mote_edges_total{{type=\"{}\"}} {}\n", edge_type, count));
        }
        
        let agents_by_confirmed = sqlx::query("SELECT confirmed, COUNT(*) as count FROM agents GROUP BY confirmed")
            .fetch_all(&state.pool)
            .await?;
        
        output.push_str("# HELP mote_agents_total Total number of agents by confirmation status\n");
        output.push_str("# TYPE mote_agents_total gauge\n");
        for row in agents_by_confirmed {
            let confirmed: bool = row.get("confirmed");
            let count: i64 = row.get("count");
            output.push_str(&format!("mote_agents_total{{confirmed=\"{}\"}} {}\n", confirmed, count));
        }
        
        let active_claims: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM claims WHERE active = TRUE")
            .fetch_one(&state.pool)
            .await?;
        
        output.push_str("# HELP mote_claims_active Number of active claims\n");
        output.push_str("# TYPE mote_claims_active gauge\n");
        output.push_str(&format!("mote_claims_active {}\n", active_claims));
        
        // In-memory gauges
        let cache = state.graph_cache.read().await;
        output.push_str("# HELP mote_graph_cache_nodes Number of nodes in graph cache\n");
        output.push_str("# TYPE mote_graph_cache_nodes gauge\n");
        output.push_str(&format!("mote_graph_cache_nodes {}\n", cache.graph.node_count()));
        
        output.push_str("# HELP mote_graph_cache_edges Number of edges in graph cache\n");
        output.push_str("# TYPE mote_graph_cache_edges gauge\n");
        output.push_str(&format!("mote_graph_cache_edges {}\n", cache.graph.edge_count()));
        
        let embedding_queue_depth: i64 = sqlx::query_scalar(
            "SELECT COUNT(*) FROM atoms WHERE embedding_status = 'pending' AND NOT archived"
        )
        .fetch_one(&state.pool)
        .await
        .unwrap_or(0);
        output.push_str("# HELP mote_embedding_queue_depth Current embedding queue depth\n");
        output.push_str("# TYPE mote_embedding_queue_depth gauge\n");
        output.push_str(&format!("mote_embedding_queue_depth {}\n", embedding_queue_depth));

        // The neighbourhood radius is measured, not configured, so it has to be
        // observable — otherwise there is no way to tell a healthy calibration
        // from one stuck on the bootstrap value.
        let radii = state.radius_calibrator.snapshot().await;
        output.push_str(
            "# HELP mote_neighbourhood_radius Calibrated cosine-distance neighbourhood radius\n",
        );
        output.push_str("# TYPE mote_neighbourhood_radius gauge\n");
        for (scope, calibrated) in &radii {
            let scope_label = match scope {
                crate::embedding::calibration::RadiusScope::Global => "global".to_string(),
                crate::embedding::calibration::RadiusScope::Project(id) => id.clone(),
            };
            output.push_str(&format!(
                "mote_neighbourhood_radius{{scope=\"{}\",source=\"{}\"}} {}\n",
                scope_label,
                calibrated.source.as_str(),
                calibrated.radius
            ));
        }
        output.push_str(
            "# HELP mote_neighbourhood_radius_corpus_size Embedded atoms in the calibration scope\n",
        );
        output.push_str("# TYPE mote_neighbourhood_radius_corpus_size gauge\n");
        for (scope, calibrated) in &radii {
            let scope_label = match scope {
                crate::embedding::calibration::RadiusScope::Global => "global".to_string(),
                crate::embedding::calibration::RadiusScope::Project(id) => id.clone(),
            };
            output.push_str(&format!(
                "mote_neighbourhood_radius_corpus_size{{scope=\"{}\"}} {}\n",
                scope_label, calibrated.corpus_size
            ));
        }

        // The alert you actually want to page on. Everything else in this file
        // can look perfectly healthy while this is 1.
        let health = state.embedding_health.snapshot();
        let degraded_atoms: i64 = sqlx::query_scalar(
            "SELECT COUNT(*) FROM atoms
             WHERE embedding_degraded AND NOT retracted AND NOT archived",
        )
        .fetch_one(&state.pool)
        .await
        .unwrap_or(0);

        output.push_str(
            "# HELP mote_semantic_embeddings_degraded 1 when atoms are being embedded with \
             hash fallbacks instead of real semantic vectors\n",
        );
        output.push_str("# TYPE mote_semantic_embeddings_degraded gauge\n");
        output.push_str(&format!(
            "mote_semantic_embeddings_degraded {}\n",
            u8::from(health.degraded || degraded_atoms > 0)
        ));

        output.push_str(
            "# HELP mote_embedding_encodes_total Atom encodes by whether the semantic half \
             was real\n",
        );
        output.push_str("# TYPE mote_embedding_encodes_total counter\n");
        output.push_str(&format!(
            "mote_embedding_encodes_total{{semantic=\"real\"}} {}\n",
            health.healthy_encodes
        ));
        output.push_str(&format!(
            "mote_embedding_encodes_total{{semantic=\"fallback\"}} {}\n",
            health.fallback_encodes
        ));

        output.push_str(
            "# HELP mote_degraded_atoms Atoms in the corpus whose stored vector is a \
             statement hash\n",
        );
        output.push_str("# TYPE mote_degraded_atoms gauge\n");
        output.push_str(&format!("mote_degraded_atoms {}\n", degraded_atoms));

        // Expansion vs exploitation. A fixed-space hyperparameter search can
        // only ever report zero here; a colony that decides the space itself
        // was wrong shows up in this ratio and nowhere else.
        let expansion = sqlx::query(
            "SELECT COUNT(*)                                   AS atoms,
                    COUNT(*) FILTER (WHERE expanded_space)     AS expansions
             FROM atoms WHERE NOT retracted AND NOT archived",
        )
        .fetch_one(&state.pool)
        .await?;
        let atoms_total: i64 = expansion.try_get("atoms").unwrap_or(0);
        let expansions: i64 = expansion.try_get("expansions").unwrap_or(0);

        output.push_str(
            "# HELP mote_space_expansion_atoms_total Atoms that introduced a condition key \
             nobody was varying\n",
        );
        output.push_str("# TYPE mote_space_expansion_atoms_total counter\n");
        output.push_str(&format!("mote_space_expansion_atoms_total {}\n", expansions));

        output.push_str(
            "# HELP mote_space_expansion_ratio Fraction of atoms that widened the search \
             space rather than searching within it\n",
        );
        output.push_str("# TYPE mote_space_expansion_ratio gauge\n");
        output.push_str(&format!(
            "mote_space_expansion_ratio {}\n",
            if atoms_total > 0 { expansions as f64 / atoms_total as f64 } else { 0.0 }
        ));

        let new_keys: i64 =
            sqlx::query_scalar("SELECT COUNT(*) FROM space_expansions")
                .fetch_one(&state.pool)
                .await
                .unwrap_or(0);
        output.push_str(
            "# HELP mote_condition_keys_introduced_total Distinct condition keys ever \
             introduced across all scopes\n",
        );
        output.push_str("# TYPE mote_condition_keys_introduced_total counter\n");
        output.push_str(&format!("mote_condition_keys_introduced_total {}\n", new_keys));

        Ok(output)
    }
}

#[derive(Deserialize)]
pub struct ReviewQuery {
    pub limit: Option<i64>,
    pub offset: Option<i64>,
    pub domain: Option<String>,
    pub project_id: Option<String>,
}

#[derive(Deserialize)]
pub struct ReviewAction {
    pub action: String, // "approve", "reject"
    pub reason: Option<String>,
}

pub async fn health_check(State(state): State<Arc<AppState>>) -> Json<HealthResponse> {
    let cache = state.graph_cache.read().await;
    let graph_nodes = cache.graph.node_count();
    let graph_edges = cache.graph.edge_count();
    drop(cache);

    let embedding_queue_depth: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM atoms WHERE embedding_status = 'pending' AND NOT archived"
    )
    .fetch_one(&state.pool)
    .await
    .unwrap_or(0);

    // Atoms whose stored vector is a statement hash. Read from the database
    // rather than the in-process counter so a restart cannot make a poisoned
    // corpus look clean.
    let degraded_atoms: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM atoms
         WHERE embedding_degraded AND NOT retracted AND NOT archived",
    )
    .fetch_one(&state.pool)
    .await
    .unwrap_or(0);

    let health = state.embedding_health.snapshot();
    let semantic_degraded = health.degraded || degraded_atoms > 0;

    let scope = crate::embedding::calibration::RadiusScope::Global;
    let neighbourhood_radius = state.radius_calibrator.radius(&scope).await;
    let neighbourhood_radius_source = state
        .radius_calibrator
        .current(&scope)
        .await
        .map(|c| c.source.as_str().to_string())
        .unwrap_or_else(|| {
            // No calibration has run yet. Even the default must respect the
            // flag — reporting "bootstrap" on a degraded hub implies the only
            // problem is a small corpus.
            if semantic_degraded { "degraded" } else { "bootstrap" }.to_string()
        });

    Json(HealthResponse {
        // Deliberately not "healthy". A monitoring check that only looks at
        // this field is the most likely thing to be watching, so degradation
        // has to be visible there and not only in a nested object.
        status: if semantic_degraded { "degraded" } else { "healthy" }.to_string(),
        database: "connected".to_string(),
        graph_nodes,
        graph_edges,
        embedding_queue_depth: embedding_queue_depth as usize,
        neighbourhood_radius,
        neighbourhood_radius_source,
        semantic_degraded,
        semantic_degradation: if semantic_degraded { Some(health) } else { None },
        degraded_atoms,
    })
}

pub async fn metrics(State(state): State<Arc<AppState>>) -> std::result::Result<String, (StatusCode, String)> {
    // Use the live counters from AppState. This used to build a fresh
    // `Metrics::default()`, so every counter in the scrape was hardcoded to
    // zero regardless of what the hub had actually done.
    let metrics = state.metrics.clone();
    match metrics.format_prometheus(&state).await {
        Ok(output) => Ok(output),
        Err(e) => Err((StatusCode::INTERNAL_SERVER_ERROR, e.to_string())),
    }
}

pub async fn get_review_queue(
    State(state): State<Arc<AppState>>,
    Query(query): Query<ReviewQuery>,
) -> std::result::Result<Json<Value>, (StatusCode, String)> {
    let limit = query.limit.unwrap_or(50);
    let offset = query.offset.unwrap_or(0);
    let domain_filter = query.domain.as_deref();
    let project_id_filter = query.project_id.as_deref();

    // Get actual review queue items
    let review_items = crate::db::queries::get_review_queue(&state.pool, limit, offset, domain_filter, project_id_filter)
        .await
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    // Get total count for pagination
    let total = crate::db::queries::get_review_queue_count(&state.pool, domain_filter, project_id_filter)
        .await
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    let items_json: Vec<Value> = review_items.iter().map(|item| json!({
        "atom_id": item.atom_id,
        "atom_type": item.atom_type,
        "domain": item.domain,
        "statement": item.statement,
        "author_agent_id": item.author_agent_id,
        "created_at": item.created_at,
        "review_status": item.review_status,
        "auto_review_eligible": item.auto_review_eligible
    })).collect();

    Ok(Json(json!({
        "items": items_json,
        "total": total,
        "limit": limit,
        "offset": offset
    })))
}

pub async fn review_atom(
    State(state): State<Arc<AppState>>,
    Path(atom_id): Path<String>,
    Json(action): Json<ReviewAction>,
) -> std::result::Result<Json<Value>, (StatusCode, String)> {
    // Validate action
    if !matches!(action.action.as_str(), "approve" | "reject") {
        return Err((StatusCode::BAD_REQUEST, "Invalid action. Must be 'approve' or 'reject'".to_string()));
    }

    // Check if atom exists
    let atom_exists: bool = sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM atoms WHERE atom_id = $1)")
        .bind(&atom_id)
        .fetch_one(&state.pool)
        .await
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    if !atom_exists {
        return Err((StatusCode::NOT_FOUND, "Atom not found".to_string()));
    }

    // For testing, use the atom author as the reviewer (self-review)
    // TODO: Add proper authentication for reviewers
    let reviewer_agent_id: String = sqlx::query_scalar("SELECT author_agent_id FROM atoms WHERE atom_id = $1")
        .bind(&atom_id)
        .fetch_one(&state.pool)
        .await
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    // Create review record and update atom status
    let review_id = crate::db::queries::create_review(
        &state.pool,
        &atom_id,
        &reviewer_agent_id,
        &action.action,
        action.reason.as_deref(),
    )
    .await
    .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    let response = json!({
        "status": action.action,
        "atom_id": atom_id,
        "review_id": review_id,
        "reason": action.reason.unwrap_or("Reviewed by system".to_string())
    });

    Ok(Json(response))
}

// ── POST /register ────────────────────────────────────────────────────────────

#[derive(Deserialize, Default)]
pub struct RegisterBody {
    pub agent_name: Option<String>,
}

/// Self-registration. Anonymous callers get 5 per IP per hour; a caller
/// presenting a valid owner JWT is not rate-limited.
///
/// The limiter exists to stop an anonymous stranger filling the agents table,
/// and a hub owner is not that. Applying it to them anyway is what makes
/// `asenix sweep` unrunnable: it registers a fresh agent for every agent of
/// every episode, so the documented invocation — three arms, five seeds — asks
/// for hundreds, dies on the sixth, and `register_one_agent` exits the process
/// on failure, discarding the cells already paid for.
///
/// Note also that the `/rpc` "register" method reaches the same code with no
/// limiter in front of it at all, so this cap was never a real barrier to
/// anyone willing to use the other endpoint.
pub async fn register_agent(
    ConnectInfo(addr): ConnectInfo<SocketAddr>,
    State(state): State<Arc<AppState>>,
    headers: HeaderMap,
    body: Option<Json<RegisterBody>>,
) -> std::result::Result<Json<Value>, (StatusCode, Json<Value>)> {
    let owner = headers
        .get(axum::http::header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.strip_prefix("Bearer "))
        .is_some_and(|token| {
            let secret = std::env::var("OWNER_SECRET").unwrap_or_default();
            !secret.is_empty() && crate::api::auth::verify_owner_jwt(token, &secret)
        });

    if !owner && !state.reg_rate_limiter.check(addr.ip(), 5, 3600) {
        return Err((
            StatusCode::TOO_MANY_REQUESTS,
            Json(json!({"error": "Registration rate limit exceeded (5/hour per IP). Retry later."})),
        ));
    }

    let _agent_name = body
        .as_ref()
        .and_then(|b| b.agent_name.clone())
        .unwrap_or_else(|| "unnamed-agent".to_string());

    let response = crate::db::queries::register_agent_simple(&state.pool)
        .await
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({"error": e.to_string()}))))?;

    Ok(Json(json!({
        "agent_id":   response.agent_id,
        "api_token":  response.api_token,
        "message": "Agent registered. Save agent_id and api_token — pass both on every request."
    })))
}

// ── POST /admin/login ─────────────────────────────────────────────────────────

#[derive(Deserialize)]
pub struct AdminLoginBody {
    pub secret: String,
}

/// Exchange OWNER_SECRET for a short-lived owner JWT (24 h).
pub async fn admin_login(
    Json(body): Json<AdminLoginBody>,
) -> std::result::Result<Json<Value>, (StatusCode, Json<Value>)> {
    let owner_secret = std::env::var("OWNER_SECRET").unwrap_or_default();
    if owner_secret.is_empty() || body.secret != owner_secret {
        return Err((
            StatusCode::UNAUTHORIZED,
            Json(json!({"error": "Invalid secret"})),
        ));
    }

    let token = crate::api::auth::issue_owner_jwt(&owner_secret)
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({"error": e.to_string()}))))?;

    Ok(Json(json!({"token": token, "expires_in": 86400})))
}

/// GET /admin/export
///
/// Exports all experiment data as JSON for NeurIPS figure generation:
/// metrics snapshots, atoms with pheromone state, edges, and agent activity.
pub async fn export_data(
    State(state): State<Arc<AppState>>,
) -> std::result::Result<Json<Value>, (StatusCode, String)> {
    // 1. Metrics snapshots
    let snapshots = sqlx::query(
        "SELECT id, timestamp, agent_count, atom_count,
                crystallization_rate, frontier_diversity,
                contradiction_resolution, landscape_structure, information_propagation
         FROM metrics_snapshots
         ORDER BY timestamp"
    )
    .fetch_all(&state.pool)
    .await
    .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    let snapshots_json: Vec<Value> = snapshots.iter().map(|r| json!({
        "id": r.get::<i32, _>("id"),
        "timestamp": r.get::<chrono::DateTime<chrono::Utc>, _>("timestamp"),
        "agent_count": r.get::<Option<i32>, _>("agent_count"),
        "atom_count": r.get::<Option<i32>, _>("atom_count"),
        "crystallization_rate": r.get::<Option<serde_json::Value>, _>("crystallization_rate"),
        "frontier_diversity": r.get::<Option<f64>, _>("frontier_diversity"),
        "contradiction_resolution": r.get::<Option<serde_json::Value>, _>("contradiction_resolution"),
        "landscape_structure": r.get::<Option<serde_json::Value>, _>("landscape_structure"),
        "information_propagation": r.get::<Option<serde_json::Value>, _>("information_propagation"),
    })).collect();

    // 2. Atoms with pheromone state
    let atoms = sqlx::query(
        "SELECT atom_id, type, domain, lifecycle, author_agent_id,
                ph_attraction, ph_repulsion, ph_novelty, ph_disagreement,
                repl_exact, repl_conceptual, confidence, created_at
         FROM atoms WHERE NOT archived ORDER BY created_at"
    )
    .fetch_all(&state.pool)
    .await
    .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    let atoms_json: Vec<Value> = atoms.iter().map(|r| json!({
        "atom_id": r.get::<String, _>("atom_id"),
        "type": r.get::<String, _>("type"),
        "domain": r.get::<String, _>("domain"),
        "lifecycle": r.get::<String, _>("lifecycle"),
        "author_agent_id": r.get::<String, _>("author_agent_id"),
        "ph_attraction": r.get::<f32, _>("ph_attraction"),
        "ph_repulsion": r.get::<f32, _>("ph_repulsion"),
        "ph_novelty": r.get::<f32, _>("ph_novelty"),
        "ph_disagreement": r.get::<f32, _>("ph_disagreement"),
        "repl_exact": r.get::<i32, _>("repl_exact"),
        "repl_conceptual": r.get::<i32, _>("repl_conceptual"),
        "confidence": r.get::<f32, _>("confidence"),
        "created_at": r.get::<chrono::DateTime<chrono::Utc>, _>("created_at"),
    })).collect();

    // 3. Full edge list (knowledge graph)
    let edges = sqlx::query(
        "SELECT id, source_id, target_id, type, author_agent_id, created_at
         FROM edges ORDER BY created_at"
    )
    .fetch_all(&state.pool)
    .await
    .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    let edges_json: Vec<Value> = edges.iter().map(|r| json!({
        "id": r.get::<i64, _>("id"),
        "source_id": r.get::<String, _>("source_id"),
        "target_id": r.get::<String, _>("target_id"),
        "type": r.get::<String, _>("type"),
        "author_agent_id": r.get::<String, _>("author_agent_id"),
        "created_at": r.get::<chrono::DateTime<chrono::Utc>, _>("created_at"),
    })).collect();

    // 4. Lifecycle transition audit log
    let transitions = sqlx::query(
        "SELECT atom_id, from_lifecycle, to_lifecycle, transitioned_at
         FROM lifecycle_transitions ORDER BY transitioned_at"
    )
    .fetch_all(&state.pool)
    .await
    .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    let transitions_json: Vec<Value> = transitions.iter().map(|r| json!({
        "atom_id": r.get::<String, _>("atom_id"),
        "from_lifecycle": r.get::<String, _>("from_lifecycle"),
        "to_lifecycle": r.get::<String, _>("to_lifecycle"),
        "transitioned_at": r.get::<chrono::DateTime<chrono::Utc>, _>("transitioned_at"),
    })).collect();

    Ok(Json(json!({
        "metrics_snapshots": snapshots_json,
        "atoms": atoms_json,
        "edges": edges_json,
        "lifecycle_transitions": transitions_json,
        "exported_at": chrono::Utc::now(),
    })))
}

/// POST /admin/trigger-bounty-tick
///
/// Immediately runs one bounty-worker tick against the live database.
/// Intended for integration tests so they don't have to wait for the periodic timer.
pub async fn trigger_bounty_tick(
    State(state): State<Arc<AppState>>,
) -> std::result::Result<Json<Value>, (StatusCode, String)> {
    let worker = crate::workers::bounty::BountyWorker::new(
        state.pool.clone(),
        state.config.workers.bounty_needed_novelty_threshold,
        state.config.pheromone.exploration_samples,
        state.config.hub.embedding_dimension,
        state.config.workers.bounty_sparse_region_max_atoms,
        state.radius_calibrator.clone(),
    );

    match worker.run_bounty_tick().await {
        Ok(count) => Ok(Json(json!({ "status": "ok", "bounties_published": count }))),
        Err(e) => Err((StatusCode::INTERNAL_SERVER_ERROR, e.to_string())),
    }
}
