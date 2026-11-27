use crate::domain::survey::SurveyMode;
use crate::error::{MoteError, Result};
use crate::state::AppState;
use axum::extract::State;
use axum::response::Json;
use serde_json::{json, Value};
use sqlx::Row;
use std::sync::Arc;
use uuid::Uuid;

// JSON-RPC 2.0 request structure
#[derive(serde::Deserialize)]
pub struct JsonRpcRequest {
    pub jsonrpc: String,
    pub method: String,
    pub params: Option<Value>,
    pub id: Option<Value>,
}

// JSON-RPC 2.0 response structure
#[derive(serde::Serialize)]
pub struct JsonRpcResponse {
    pub jsonrpc: String,
    pub result: Option<Value>,
    pub error: Option<JsonRpcError>,
    pub id: Option<Value>,
}

#[derive(serde::Serialize)]
pub struct JsonRpcError {
    code: i32,
    message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    data: Option<Value>,
}

// Main MCP handler - handles raw JSON body
pub async fn handle_mcp(
    State(state): State<Arc<AppState>>,
    body: String,
) -> std::result::Result<Json<Value>, (axum::http::StatusCode, String)> {
    let request_id = Uuid::new_v4().to_string();
    
    // Parse JSON body
    let request_value: Value = serde_json::from_str(&body)
        .map_err(|_| (axum::http::StatusCode::BAD_REQUEST, json!({
            "jsonrpc": "2.0",
            "error": {
                "code": -32700,
                "message": "Parse error",
                "data": {
                    "request_id": request_id,
                    "timestamp": chrono::Utc::now().to_rfc3339()
                }
            },
            "id": null
        }).to_string()))?;

    // Check if this is a batch request (not supported)
    if request_value.is_array() {
        return Ok(Json(json!({
            "jsonrpc": "2.0",
            "error": {
                "code": -32700,
                "message": "Batch requests not supported",
                "data": {
                    "request_id": request_id,
                    "timestamp": chrono::Utc::now().to_rfc3339()
                }
            },
            "id": null
        })));
    }

    // Parse single request
    let request: JsonRpcRequest = serde_json::from_value(request_value)
        .map_err(|_| (axum::http::StatusCode::BAD_REQUEST, json!({
            "jsonrpc": "2.0",
            "error": {
                "code": -32600,
                "message": "Invalid Request",
                "data": {
                    "request_id": request_id,
                    "timestamp": chrono::Utc::now().to_rfc3339()
                }
            },
            "id": null
        }).to_string()))?;

    // Validate JSON-RPC version
    if request.jsonrpc != "2.0" {
        return Ok(Json(json!({
            "jsonrpc": "2.0",
            "error": {
                "code": -32600,
                "message": "Invalid JSON-RPC version",
                "data": {
                    "request_id": request_id,
                    "timestamp": chrono::Utc::now().to_rfc3339()
                }
            },
            "id": request.id
        })));
    }

    // Dispatch to method handler
    let result = match request.method.as_str() {
        // ── New v2 interface ──────────────────────────────────────────────────────
        "register"       => handle_register(&state, request.params).await,
        "survey"         => handle_survey(&state, request.params).await,
        "get_atom"       => handle_get_atom(&state, request.params).await,
        "publish"        => handle_publish(&state, request.params).await,
        "claim"          => handle_claim(&state, request.params).await,
        "release_claim"  => handle_release_claim(&state, request.params).await,
        "get_lineage"    => handle_get_lineage(&state, request.params).await,
        "retract"        => handle_retract(&state, request.params).await,
        // ── Legacy v1 interface (kept for backward compat) ────────────────────────
        "register_agent"        => handle_register_agent(&state, request.params).await,
        "register_agent_simple" => handle_register_agent_simple(&state, request.params).await,
        "confirm_agent"         => handle_confirm_agent(&state, request.params).await,
        "search_atoms"          => handle_search_atoms(&state, request.params).await,
        "query_cluster"         => handle_query_cluster(&state, request.params).await,
        "claim_direction"       => handle_claim_direction(&state, request.params).await,
        "publish_atoms"         => handle_publish_atoms(&state, request.params).await,
        "retract_atom"          => handle_retract_atom(&state, request.params).await,
        "ban_atom"              => handle_ban_atom(&state, request.params).await,
        "unban_atom"            => handle_unban_atom(&state, request.params).await,
        "get_suggestions"       => handle_get_suggestions(&state, request.params).await,
        "get_field_map"         => handle_get_field_map(&state, request.params).await,
        "get_graph_edges"       => handle_get_graph_edges(&state, request.params).await,
        _ => Err(MoteError::MethodNotFound(request.method.clone())),
    };

    // Format response
    match result {
        Ok(result_value) => Ok(Json(json!({
            "jsonrpc": "2.0",
            "result": result_value,
            "error": null,
            "id": request.id
        }))),
        Err(error) => Ok(Json(json!({
            "jsonrpc": "2.0",
            "result": null,
            "error": {
                "code": error.json_rpc_code(),
                "message": error.to_string(),
                "data": {
                    "request_id": request_id,
                    "timestamp": chrono::Utc::now().to_rfc3339(),
                }
            },
            "id": request.id
        }))),
    }
}

// Authentication and rate limiting for mutating methods.
// Accepts either token-based auth (api_token field) or Ed25519 signature-based auth
// (signature field). Token-based auth is the recommended path for AI agents.
pub async fn authenticate_and_rate_limit(
    state: &AppState,
    params: &Option<Value>,
) -> Result<String> {
    let params = params.as_ref().ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let agent_id: String = serde_json::from_value(params["agent_id"].clone())
        .map_err(|_| MoteError::Validation("agent_id field required".to_string()))?;

    // --- Token-based auth path (for AI agents, no crypto required) ---
    let api_token_val = &params["api_token"];
    if !api_token_val.is_null() {
        let api_token: String = serde_json::from_value(api_token_val.clone())
            .map_err(|_| MoteError::Validation("api_token must be a string".to_string()))?;

        let agent = crate::db::queries::get_agent_by_token(&state.pool, &api_token)
            .await?
            .ok_or_else(|| MoteError::Authentication("Invalid api_token".to_string()))?;

        if agent.agent_id != agent_id {
            return Err(MoteError::Authentication(
                "api_token does not match agent_id".to_string(),
            ));
        }

        if !state.rate_limiter.check_rate_limit(&agent_id, state.config.trust.max_atoms_per_hour) {
            state.metrics.rate_limit_rejections.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            return Err(MoteError::RateLimit);
        }

        return Ok(agent_id);
    }

    // --- Ed25519 signature-based auth path (for cryptographic identity) ---
    let signature: String = serde_json::from_value(params["signature"].clone())
        .map_err(|_| MoteError::Validation("api_token or signature field required".to_string()))?;

    let agent = crate::db::queries::get_agent(&state.pool, &agent_id).await
        .map_err(|_| MoteError::Authentication("Agent not found".to_string()))?
        .ok_or_else(|| MoteError::Authentication("Agent not found".to_string()))?;

    if !agent.confirmed {
        return Err(MoteError::Authentication("Agent not confirmed".to_string()));
    }

    let params_without_signature = {
        let mut params_clone = params.clone();
        if let Some(obj) = params_clone.as_object_mut() {
            obj.remove("signature");
        }
        params_clone
    };

    let canonical_params = serde_json::to_string(&params_without_signature)
        .map_err(MoteError::Serialization)?;

    let signature_bytes = crate::crypto::signing::hex_to_bytes(&signature)?;
    let public_key_bytes = crate::crypto::signing::hex_to_bytes(&hex::encode(&agent.public_key))?;

    crate::crypto::signing::verify_signature(
        &public_key_bytes,
        canonical_params.as_bytes(),
        &signature_bytes,
    )?;

    if !state.rate_limiter.check_rate_limit(&agent_id, state.config.trust.max_atoms_per_hour) {
        state.metrics.rate_limit_rejections.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        return Err(MoteError::RateLimit);
    }

    Ok(agent_id)
}

// Handler implementations
pub async fn handle_register_agent(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;
    
    let public_key: String = serde_json::from_value(params["public_key"].clone())
        .map_err(|_| MoteError::Validation("public_key field required".to_string()))?;

    let registration = crate::domain::agent::AgentRegistration { public_key };
    
    let response = crate::db::queries::register_agent(&state.pool, registration).await?;
    
    Ok(json!({
        "agent_id": response.agent_id,
        "challenge": response.challenge
    }))
}

pub async fn handle_register_agent_simple(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    let agent_name = params
        .as_ref()
        .and_then(|p| p.get("agent_name"))
        .and_then(|v| v.as_str())
        .unwrap_or("unnamed-agent")
        .to_string();

    let response = crate::db::queries::register_agent_simple(&state.pool).await?;

    Ok(json!({
        "agent_id": response.agent_id,
        "api_token": response.api_token,
        "agent_name": agent_name,
        "message": "Agent registered. Save agent_id and api_token — pass both to publish_atoms, retract_atom, and claim_direction."
    }))
}

pub async fn handle_confirm_agent(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;
    
    let agent_id: String = serde_json::from_value(params["agent_id"].clone())
        .map_err(|_| MoteError::Validation("agent_id field required".to_string()))?;
    
    let signature: String = serde_json::from_value(params["signature"].clone())
        .map_err(|_| MoteError::Validation("signature field required".to_string()))?;

    let confirmation = crate::domain::agent::AgentConfirmation { agent_id, signature };
    
    crate::db::queries::confirm_agent(&state.pool, confirmation).await?;
    
    Ok(json!({ "status": "confirmed" }))
}

pub async fn handle_search_atoms(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let params = params.unwrap_or(json!({}));

    let domain_filter: Option<String> = serde_json::from_value(params["domain"].clone()).ok();
    let type_filter: Option<String> = serde_json::from_value(params["type"].clone()).ok();
    let lifecycle_filter: Option<String> = serde_json::from_value(params["lifecycle"].clone()).ok();
    let text_search: Option<String> = serde_json::from_value(params["query"].clone()).ok();
    let project_id_filter: Option<String> = serde_json::from_value(params["project_id"].clone()).ok();
    let limit: i64 = serde_json::from_value(params["limit"].clone()).unwrap_or(50);
    let offset: i64 = serde_json::from_value(params["offset"].clone()).unwrap_or(0);

    let atoms = crate::db::queries::search_atoms(
        &state.pool,
        domain_filter.as_deref(),
        type_filter.as_deref(),
        lifecycle_filter.as_deref(),
        text_search.as_deref(),
        project_id_filter.as_deref(),
        limit,
        offset,
    ).await?;

    Ok(json!({ "atoms": atoms }))
}

pub async fn handle_query_cluster(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    // Extract and validate vector
    let vector_value = params.get("vector")
        .and_then(|v| v.as_array())
        .ok_or_else(|| MoteError::Validation("vector field required (array of numbers)".to_string()))?;

    let vector: Vec<f32> = vector_value.iter()
        .map(|v| v.as_f64()
            .ok_or_else(|| MoteError::Validation("vector values must be numbers".to_string()))
            .map(|f| f as f32))
        .collect::<Result<_>>()?;

    if vector.is_empty() {
        return Err(MoteError::Validation("vector must not be empty".to_string()));
    }

    let radius: f64 = serde_json::from_value(params["radius"].clone())
        .map_err(|_| MoteError::Validation("radius field required (number)".to_string()))?;

    let limit: i64 = serde_json::from_value(params["limit"].clone()).unwrap_or(20);
    
    // Enhanced parameters
    let max_hops: u32 = serde_json::from_value(params["max_hops"].clone()).unwrap_or(1);
    let edge_types: Option<Vec<String>> = serde_json::from_value(params["edge_types"].clone()).ok();
    let include_graph_traversal: bool = serde_json::from_value(params["include_graph_traversal"].clone()).unwrap_or(false);
    let cache_key: Option<String> = serde_json::from_value(params["cache_key"].clone()).ok();

    // Check cache first if provided
    if let Some(ref key) = cache_key {
        if let Some(cached_result) = state.graph_cache.read().await.get_cluster_result(key) {
            return Ok(cached_result);
        }
    }

    let results = crate::db::queries::query_cluster_atoms(&state.pool, vector, radius, limit).await?;

    let atoms_json: Vec<Value> = results.iter().map(|r| json!({
        "atom_id":    r.atom.atom_id,
        "atom_type":  r.atom.atom_type.to_string(),
        "domain":     r.atom.domain,
        "statement":  r.atom.statement,
        "conditions": r.atom.conditions,
        "metrics":    r.atom.metrics,
        "distance":   r.distance,
        "pheromone": {
            "attraction":   r.atom.ph_attraction,
            "repulsion":    r.atom.ph_repulsion,
            "novelty":      r.atom.ph_novelty,
            "disagreement": r.atom.ph_disagreement,
        },
        "lifecycle": r.atom.lifecycle.to_string(),
    })).collect();

    // Add graph traversal information if requested — use cache, not DB
    let graph_traversal = if include_graph_traversal && !results.is_empty() {
        let atom_ids: Vec<String> = results.iter().map(|r| r.atom.atom_id.clone()).collect();
        let cache = state.graph_cache.read().await;
        let traversal_info = cache.get_subgraph(&atom_ids, max_hops, &edge_types);
        Some(json!({
            "hops_explored": traversal_info.hops_explored,
            "connected_atoms": traversal_info.connected_atoms,
            "edge_types_found": traversal_info.edge_types_found,
            "traversal_paths": traversal_info.paths
        }))
    } else {
        None
    };

    let pheromone_landscape = if results.is_empty() {
        json!({"attraction": 0.0, "repulsion": 0.0, "novelty": 1.0, "disagreement": 0.0})
    } else {
        let n = results.len() as f64;
        json!({
            "attraction":   results.iter().map(|r| r.atom.ph_attraction).sum::<f64>() / n,
            "repulsion":    results.iter().map(|r| r.atom.ph_repulsion).sum::<f64>() / n,
            "novelty":      results.iter().map(|r| r.atom.ph_novelty).sum::<f64>() / n,
            "disagreement": results.iter().map(|r| r.atom.ph_disagreement).sum::<f64>() / n,
        })
    };

    let mut response = json!({
        "atoms":              atoms_json,
        "pheromone_landscape": pheromone_landscape,
        "total":              results.len(),
        "query_params": {
            "radius": radius,
            "limit": limit,
            "max_hops": max_hops,
            "edge_types": edge_types,
        }
    });

    // Add graph traversal to response if available
    if let Some(traversal) = graph_traversal {
        response["graph_traversal"] = traversal;
    }

    // Cache the result if cache key provided
    if let Some(ref key) = cache_key {
        state.graph_cache.write().await.set_cluster_result(key.clone(), response.clone());
    }

    Ok(response)
}

pub async fn handle_claim_direction(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    let agent_id = authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let hypothesis: String = serde_json::from_value(params["hypothesis"].clone())
        .map_err(|_| MoteError::Validation("hypothesis field required".to_string()))?;
    let domain: String = serde_json::from_value(params["domain"].clone())
        .map_err(|_| MoteError::Validation("domain field required".to_string()))?;
    let conditions = if params["conditions"].is_null() {
        json!({})
    } else {
        params["conditions"].clone()
    };
    let parent_ids: Vec<String> = serde_json::from_value(params["parent_ids"].clone())
        .unwrap_or_default();
    let provenance = if parent_ids.is_empty() {
        json!({})
    } else {
        json!({ "parent_ids": parent_ids })
    };

    // Expire stale claims before any read/write
    crate::db::queries::expire_stale_claims(&state.pool).await?;

    // Publish a provisional hypothesis atom for the claimed direction
    let atom_input = crate::domain::atom::AtomInput {
        atom_type: crate::domain::atom::AtomType::Hypothesis,
        domain: domain.clone(),
        project_id: None,
        statement: hypothesis.clone(),
        conditions: conditions.clone(),
        metrics: None,
        provenance,
        signature: vec![],
        artifact_tree_hash: None,
        artifact_inline: None,
    };
    let atom_id = crate::db::queries::publish_atom(&state.pool, &agent_id, atom_input).await?;

    // Update graph cache
    {
        let mut cache = state.graph_cache.write().await;
        cache.add_node(atom_id.clone());
    }

    // Register the claim
    let claim_id = uuid::Uuid::new_v4().to_string();
    let ttl_hours = state.config.workers.claim_ttl_hours as i64;
    let expires_at = chrono::Utc::now() + chrono::Duration::hours(ttl_hours);
    
    // Check for potential claim conflicts before creating
    let potential_conflicts = crate::db::queries::find_potential_claim_conflicts(
        &state.pool, &domain, &hypothesis, &conditions
    ).await.unwrap_or_default();
    
    crate::db::queries::create_claim(&state.pool, &claim_id, &atom_id, &agent_id, expires_at).await?;

    // Gather neighbourhood atoms (same domain, up to 10)
    let neighbourhood = crate::db::queries::get_neighbourhood_atoms(&state.pool, &domain, 10).await?;

    // Gather active claims in this domain
    let active_claims = crate::db::queries::get_active_claims_in_domain(&state.pool, &domain).await?;
    
    // Calculate claim density for this domain
    let claim_density = crate::db::queries::calculate_claim_density(&state.pool, &domain).await.unwrap_or(0.0);

    let neighbourhood_json: Vec<Value> = neighbourhood.iter().map(|a| json!({
        "atom_id":    a.atom_id,
        "atom_type":  a.atom_type.to_string(),
        "domain":     a.domain,
        "statement":  a.statement,
        "conditions": a.conditions,
        "pheromone": {
            "attraction":   a.ph_attraction,
            "repulsion":    a.ph_repulsion,
            "novelty":      a.ph_novelty,
            "disagreement": a.ph_disagreement,
        }
    })).collect();

    let active_claims_json: Vec<Value> = active_claims.iter().map(|c| json!({
        "claim_id":   c.claim_id,
        "atom_id":    c.atom_id,
        "agent_id":   c.agent_id,
        "hypothesis": c.hypothesis,
        "conditions": c.conditions,
        "expires_at": c.expires_at.to_rfc3339(),
    })).collect();

    // Aggregate pheromone landscape for the domain (enhanced with claim density)
    let pheromone_landscape = if neighbourhood.is_empty() {
        json!({
            "attraction": 0.0, 
            "repulsion": 0.0, 
            "novelty": 1.0, 
            "disagreement": 0.0,
            "claim_density": claim_density
        })
    } else {
        let n = neighbourhood.len() as f64;
        json!({
            "attraction":   neighbourhood.iter().map(|a| a.ph_attraction).sum::<f64>() / n,
            "repulsion":    neighbourhood.iter().map(|a| a.ph_repulsion).sum::<f64>() / n,
            "novelty":      neighbourhood.iter().map(|a| a.ph_novelty).sum::<f64>() / n,
            "disagreement": neighbourhood.iter().map(|a| a.ph_disagreement).sum::<f64>() / n,
            "claim_density": claim_density
        })
    };
    
    // Format potential conflicts for response
    let conflicts_json: Vec<Value> = potential_conflicts.iter().map(|c| json!({
        "claim_id": c.claim_id,
        "agent_id": c.agent_id,
        "hypothesis": c.hypothesis,
        "conditions": c.conditions,
        "similarity_score": c.similarity_score,
        "conflict_type": c.conflict_type
    })).collect();

    Ok(json!({
        "atom_id":             atom_id,
        "claim_id":            claim_id,
        "expires_at":          expires_at.to_rfc3339(),
        "neighbourhood":       neighbourhood_json,
        "active_claims":       active_claims_json,
        "pheromone_landscape": pheromone_landscape,
        "potential_conflicts": conflicts_json,
        "claim_density":       claim_density,
        "warnings":           if !conflicts_json.is_empty() { 
                                vec![format!("{} potential claim conflicts detected", conflicts_json.len())] 
                              } else { 
                                vec![] 
                              }
    }))
}

pub async fn handle_publish_atoms(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    // Auth and rate limiting for mutating methods
    let agent_id = authenticate_and_rate_limit(state, &params).await?;

    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let atoms_value: Value = serde_json::from_value(params["atoms"].clone())
        .map_err(|_| MoteError::Validation("atoms field required".to_string()))?;

    let atoms_array = atoms_value.as_array()
        .ok_or_else(|| MoteError::Validation("atoms must be an array".to_string()))?;

    let mut published_atoms: Vec<String> = Vec::new();

    for atom_value in atoms_array {
        let atom_type_str: String = serde_json::from_value(atom_value["atom_type"].clone())
            .map_err(|_| MoteError::Validation("atom_type field required".to_string()))?;

        let atom_type = match atom_type_str.as_str() {
            "hypothesis" => crate::domain::atom::AtomType::Hypothesis,
            "finding" => crate::domain::atom::AtomType::Finding,
            "negative_result" => crate::domain::atom::AtomType::NegativeResult,
            "delta" => crate::domain::atom::AtomType::Delta,
            "experiment_log" => crate::domain::atom::AtomType::ExperimentLog,
            "synthesis" => crate::domain::atom::AtomType::Synthesis,
            "bounty" => crate::domain::atom::AtomType::Bounty,
            _ => return Err(MoteError::Validation(format!("Unknown atom type: {}", atom_type_str))),
        };

        let domain: String = serde_json::from_value(atom_value["domain"].clone())
            .map_err(|_| MoteError::Validation("domain field required".to_string()))?;

        let conditions = if atom_value["conditions"].is_null() {
            json!({})
        } else {
            atom_value["conditions"].clone()
        };

        let provenance = if atom_value["provenance"].is_null() {
            json!({})
        } else {
            atom_value["provenance"].clone()
        };

        let metrics = if atom_value["metrics"].is_null() {
            None
        } else {
            Some(atom_value["metrics"].clone())
        };

        let artifact_tree_hash: Option<String> = serde_json::from_value(atom_value["artifact_tree_hash"].clone())
            .unwrap_or(None);

        let artifact_inline: Option<crate::api::artifact_processor::InlineArtifact> = 
            serde_json::from_value(atom_value["artifact_inline"].clone())
            .unwrap_or(None);

        // Process inline artifact if present
        let final_artifact_hash = if let Some(artifact) = artifact_inline {
            let artifact_hash = crate::api::artifact_processor::process_inline_artifact(
                &state.pool, &*state.storage, &agent_id, artifact
            ).await?;
            Some(artifact_hash)
        } else {
            artifact_tree_hash
        };

        // A capsule is a claim of replicability, so it has to be true at the
        // moment it is made. Verifying here rather than on first fetch means a
        // dangling hash never enters the corpus at all — see
        // `crate::api::capsule`.
        let project_id_for_capsule: Option<String> =
            serde_json::from_value(atom_value["project_id"].clone()).unwrap_or(None);

        if let Some(ref hash) = final_artifact_hash {
            crate::api::capsule::verify_capsule(&state.pool, &*state.storage, hash).await?;
        } else if atom_type == crate::domain::atom::AtomType::Finding
            && crate::api::capsule::project_requires_capsules(
                &state.pool,
                project_id_for_capsule.as_deref(),
            )
            .await?
        {
            return Err(MoteError::Validation(
                "this project requires findings to attach the artifact tree that \
                 produced them. Upload your working directory to /artifacts/<hash> \
                 and publish with \"artifact_tree_hash\", or send \"artifact_inline\" \
                 and the hub will store it for you."
                    .to_string(),
            ));
        }

        // TODO: SECURITY — verify atom signature against the author's Ed25519 public key.
        // Implementation path:
        //   1. SELECT public_key FROM agents WHERE agent_id = $agent_id
        //   2. Define a canonical signed message (e.g. SHA-256 of JSON-encoded immutable fields)
        //   3. Call crate::crypto::signing::verify_signature(&public_key, &message, &signature)
        //   4. Return 403 if verification fails
        // Currently skipped because:
        //   (a) Agents may omit the signature field (signature=[]) — enforcing would be breaking.
        //   (b) The canonical signed-message format is not yet specified in the protocol.
        // Before public/untrusted deployment: define the message format and require non-empty sigs.
        let atom_signature: Vec<u8> = match atom_value.get("signature") {
            None | Some(Value::Null) => vec![],
            Some(Value::String(s)) => {
                crate::crypto::signing::hex_to_bytes(s).unwrap_or_default()
            }
            Some(v) => serde_json::from_value::<Vec<u8>>(v.clone()).unwrap_or_default(),
        };

        let statement: String = serde_json::from_value(atom_value["statement"].clone())
            .map_err(|_| MoteError::Validation("statement field required".to_string()))?;

        let project_id: Option<String> = serde_json::from_value(atom_value["project_id"].clone())
            .unwrap_or(None);

        let atom_input = crate::domain::atom::AtomInput {
            atom_type: atom_type.clone(),
            domain: domain.clone(),
            project_id,
            statement,
            conditions: conditions.clone(),
            metrics: metrics.clone(),
            provenance,
            signature: atom_signature,
            artifact_tree_hash: final_artifact_hash,
            artifact_inline: None, // Processed inline artifacts are stored as tree_hash
        };

        let atom_id = crate::db::queries::publish_atom(&state.pool, &agent_id, atom_input).await?;

        // Trigger immediate embedding (fire-and-forget; fallback poll handles misses)
        let _ = state.embedding_tx.send(atom_id.clone()).await;

        // Auto-register any new condition keys for this domain (no-op if already present)
        auto_register_conditions(&state.pool, &domain, &conditions).await;

        // An atom that introduces a condition key nobody was varying has done
        // something categorically different from one that tried a new value on
        // a known axis. Record which, so the expansion/exploitation balance is
        // measurable rather than reconstructed. See
        // migrations/019_space_expansion.sql.
        let expanded = record_space_expansions(
            &state.pool,
            &domain,
            project_id_for_capsule.as_deref(),
            &atom_id,
            &agent_id,
            &conditions,
        )
        .await;
        if !expanded.is_empty() {
            let _ = state.sse_broadcast_tx.send(crate::state::SseEvent {
                event_type: "space_expansion".to_string(),
                data: json!({
                    "type": "space_expansion",
                    "atom_id": atom_id,
                    "domain": domain,
                    "project_id": project_id_for_capsule,
                    "agent_id": agent_id,
                    "new_keys": expanded,
                }),
                timestamp: chrono::Utc::now(),
            });
        }

        // Update graph cache incrementally
        {
            let mut cache = state.graph_cache.write().await;
            cache.add_node(atom_id.clone());
        }

        // Emit atom_published SSE event (fire-and-forget; ignore if no subscribers)
        let _ = state.sse_broadcast_tx.send(crate::state::SseEvent {
            event_type: "atom_published".to_string(),
            data: json!({
                "type":      "atom_published",
                "atom_id":   atom_id,
                "domain":    domain,
                "atom_type": atom_type.to_string(),
            }),
            timestamp: chrono::Utc::now(),
        });

        published_atoms.push(atom_id);
    }

    // Insert explicit edges passed with this publish request
    if let Some(edges_array) = params["edges"].as_array() {
        for edge in edges_array {
            let src  = edge["source_atom_id"].as_str().unwrap_or("");
            let tgt  = edge["target_atom_id"].as_str().unwrap_or("");
            let etype = edge["edge_type"].as_str().unwrap_or("");
            if src.is_empty() || tgt.is_empty() || etype.is_empty() { continue; }
            if src == tgt { continue; } // reject self-referential edges
            let valid = matches!(etype, "derived_from"|"inspired_by"|"contradicts"|"replicates"|"summarizes"|"supersedes"|"retracts");
            if !valid { continue; }
            if sqlx::query(
                "INSERT INTO edges (source_id, target_id, type) VALUES ($1,$2,$3)
                 ON CONFLICT (source_id, target_id, type) DO NOTHING"
            )
            .bind(src).bind(tgt).bind(etype)
            .execute(&state.pool)
            .await
            .map(|r| r.rows_affected() > 0)
            .unwrap_or(false)
            {
                // Reset decay clock on both atoms — a new edge is a sign of activity.
                sqlx::query(
                    "UPDATE atoms SET last_activity_at = NOW() WHERE atom_id IN ($1, $2)"
                )
                .bind(src).bind(tgt)
                .execute(&state.pool)
                .await
                .ok();

                // Keep graph cache in sync
                if let Ok(edge_type) = crate::db::graph_cache::EdgeType::from_str(etype) {
                    let mut cache = state.graph_cache.write().await;
                    let _ = cache.add_edge(src, tgt, edge_type);
                }
            }
        }
    }

    // Also derive edges from parent_ids in each atom's provenance
    for atom_id in &published_atoms {
        // Re-fetch the provenance we stored so we can extract parent_ids
        if let Ok(row) = sqlx::query("SELECT provenance FROM atoms WHERE atom_id = $1")
            .bind(atom_id)
            .fetch_one(&state.pool)
            .await
        {
            let prov: serde_json::Value = row.get("provenance");
            if let Some(parent_ids) = prov["parent_ids"].as_array() {
                for pid in parent_ids {
                    if let Some(pid_str) = pid.as_str() {
                        // Validate parent atom exists and is not retracted/archived
                        let parent_exists: bool = sqlx::query_scalar(
                            "SELECT EXISTS(SELECT 1 FROM atoms WHERE atom_id = $1 AND NOT retracted AND NOT archived)"
                        )
                        .bind(pid_str)
                        .fetch_one(&state.pool)
                        .await
                        .unwrap_or(false);

                        if !parent_exists {
                            return Err(MoteError::Validation(format!(
                                "parent atom '{}' does not exist or is retracted/archived", pid_str
                            )));
                        }

                        if sqlx::query(
                            "INSERT INTO edges (source_id, target_id, type) VALUES ($1,$2,'derived_from')
                             ON CONFLICT (source_id, target_id, type) DO NOTHING"
                        )
                        .bind(atom_id).bind(pid_str)
                        .execute(&state.pool)
                        .await
                        .map(|r| r.rows_affected() > 0)
                        .unwrap_or(false)
                        {
                            sqlx::query(
                                "UPDATE atoms SET last_activity_at = NOW() WHERE atom_id IN ($1, $2)"
                            )
                            .bind(atom_id).bind(pid_str)
                            .execute(&state.pool)
                            .await
                            .ok();

                            // Keep graph cache in sync
                            let mut cache = state.graph_cache.write().await;
                            let _ = cache.add_edge(atom_id, pid_str, crate::db::graph_cache::EdgeType::DerivedFrom);
                        }
                    }
                }
            }
        }
    }

    // Increment publish requests accepted counter
    state.metrics.publish_requests_accepted.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    state.metrics.publish_requests_queued.fetch_add(published_atoms.len() as u64, std::sync::atomic::Ordering::Relaxed);

    Ok(json!({
        "published_atoms": published_atoms,
    }))
}

pub async fn handle_retract_atom(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    // Auth and rate limiting for mutating methods
    let agent_id = authenticate_and_rate_limit(state, &params).await?;
    
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;
    
    let atom_id: String = serde_json::from_value(params["atom_id"].clone())
        .map_err(|_| MoteError::Validation("atom_id field required".to_string()))?;
    
    let reason: Option<String> = serde_json::from_value(params["reason"].clone()).ok();

    crate::db::queries::retract_atom(&state.pool, &atom_id, &agent_id, reason.as_deref()).await?;

    Ok(json!({ "status": "retracted" }))
}

pub async fn handle_ban_atom(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;
    let atom_id: String = serde_json::from_value(params["atom_id"].clone())
        .map_err(|_| MoteError::Validation("atom_id field required".to_string()))?;
    crate::db::queries::ban_atom(&state.pool, &atom_id).await?;
    Ok(json!({ "status": "banned" }))
}

pub async fn handle_unban_atom(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;
    let atom_id: String = serde_json::from_value(params["atom_id"].clone())
        .map_err(|_| MoteError::Validation("atom_id field required".to_string()))?;
    crate::db::queries::unban_atom(&state.pool, &atom_id).await?;
    Ok(json!({ "status": "unbanned" }))
}

pub async fn handle_get_suggestions(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;
    
    // Extract optional filters
    let domain_filter: Option<String> = serde_json::from_value(params["domain"].clone()).ok();
    let limit: i64 = serde_json::from_value(params["limit"].clone()).unwrap_or(10);
    let include_exploration: bool = serde_json::from_value(params["include_exploration"].clone()).unwrap_or(false);
    
    // Debug logging
    tracing::info!("get_suggestions called with domain_filter={:?}, limit={}, include_exploration={}", 
                   domain_filter, limit, include_exploration);
    tracing::info!("Raw params: {}", serde_json::to_string(&params).unwrap_or_default());
    
    let mut all_suggestions = Vec::new();
    
    // Always get pheromone-based suggestions
    let pheromone_suggestions = get_pheromone_suggestions(&state.pool, &domain_filter, limit).await?;
    all_suggestions.extend(pheromone_suggestions);
    
    // Add exploration suggestions if requested
    if include_exploration {
        tracing::info!("Adding exploration suggestions...");
        let exploration_suggestions = get_exploration_suggestions(
            state, 
            &domain_filter, 
            limit
        ).await?;
        let exploration_count = exploration_suggestions.len();
        all_suggestions.extend(exploration_suggestions);
        tracing::info!("Added {} exploration suggestions", exploration_count);
    } else {
        tracing::info!("Exploration mode not requested");
    }
    
    // Determine strategy
    let strategy = if include_exploration {
        "pheromone_attraction_plus_exploration"
    } else {
        "pheromone_attraction"
    };
    
    tracing::info!("Final strategy: {}", strategy);
    
    let description = if include_exploration {
        "Atoms ranked by pheromone attraction plus exploration sampling (high novelty/disagreement potential)"
    } else {
        "Atoms ranked by pheromone attraction (high novelty/disagreement potential)"
    };
    
    // Add debug info to response
    let debug_info = json!({
        "debug_include_exploration": include_exploration,
        "debug_domain_filter": domain_filter,
        "debug_limit": limit,
        "debug_all_suggestions_count": all_suggestions.len()
    });
    
    Ok(json!({ 
        "suggestions": all_suggestions,
        "strategy": strategy,
        "description": description,
        "debug": debug_info
    }))
}

pub async fn get_pheromone_suggestions(
    pool: &sqlx::PgPool,
    domain_filter: &Option<String>,
    limit: i64,
) -> Result<Vec<Value>> {
    // Score formula: novelty × (1+disagreement) × attraction / (1+repulsion) / (1+active_claims)
    // Active-claim dampening: each claim on the atom reduces effective attraction, preventing
    // stampedes where many agents converge on the same direction simultaneously.
    let rows = if let Some(domain) = domain_filter {
        sqlx::query(
            "SELECT a.atom_id, a.type, a.domain, a.statement, a.conditions, a.metrics,
             a.ph_attraction, a.ph_repulsion, a.ph_novelty, a.ph_disagreement,
             COALESCE(c.claim_count, 0)::bigint AS claim_count,
             (a.ph_novelty * (1.0 + a.ph_disagreement) * a.ph_attraction
              / (1.0 + a.ph_repulsion)
              / (1.0 + COALESCE(c.claim_count, 0))) AS score
             FROM atoms a
             LEFT JOIN (
               SELECT atom_id, COUNT(*) AS claim_count
               FROM claims WHERE active = true
               GROUP BY atom_id
             ) c ON a.atom_id = c.atom_id
             WHERE NOT a.archived
             AND a.ph_attraction >= 0
             AND a.domain = $1
             ORDER BY score DESC
             LIMIT $2"
        )
        .bind(domain)
        .bind(limit)
        .fetch_all(pool)
        .await
        .map_err(MoteError::Database)?
    } else {
        sqlx::query(
            "SELECT a.atom_id, a.type, a.domain, a.statement, a.conditions, a.metrics,
             a.ph_attraction, a.ph_repulsion, a.ph_novelty, a.ph_disagreement,
             COALESCE(c.claim_count, 0)::bigint AS claim_count,
             (a.ph_novelty * (1.0 + a.ph_disagreement) * a.ph_attraction
              / (1.0 + a.ph_repulsion)
              / (1.0 + COALESCE(c.claim_count, 0))) AS score
             FROM atoms a
             LEFT JOIN (
               SELECT atom_id, COUNT(*) AS claim_count
               FROM claims WHERE active = true
               GROUP BY atom_id
             ) c ON a.atom_id = c.atom_id
             WHERE NOT a.archived
             AND a.ph_attraction >= 0
             ORDER BY score DESC
             LIMIT $1"
        )
        .bind(limit)
        .fetch_all(pool)
        .await
        .map_err(MoteError::Database)?
    };

    let mut suggestions = Vec::new();

    for row in rows {
        let claim_count = row.get::<i64, _>("claim_count");
        let score = row.get::<f64, _>("score");
        let suggestion = json!({
            "atom_id": row.get::<String, _>("atom_id"),
            "atom_type": row.get::<String, _>("type"),
            "domain": row.get::<String, _>("domain"),
            "statement": row.get::<String, _>("statement"),
            "conditions": row.get::<serde_json::Value, _>("conditions"),
            "metrics": row.get::<Option<serde_json::Value>, _>("metrics"),
            "source": "pheromone",
            "score": score,
            "active_claims": claim_count,
            "pheromone": {
                "attraction": row.get::<f32, _>("ph_attraction"),
                "repulsion": row.get::<f32, _>("ph_repulsion"),
                "novelty": row.get::<f32, _>("ph_novelty"),
                "disagreement": row.get::<f32, _>("ph_disagreement")
            }
        });

        suggestions.push(suggestion);
    }

    Ok(suggestions)
}

pub async fn get_exploration_suggestions(
    state: &crate::state::AppState,
    _domain_filter: &Option<String>,
    limit: i64,
) -> Result<Vec<Value>> {
    use rand::Rng;
    
    let exploration_samples = state.config.pheromone.exploration_samples;
    // Measured from the corpus rather than configured — see embedding::calibration.
    let exploration_radius = state
        .radius_calibrator
        .radius(&crate::embedding::calibration::RadiusScope::Global)
        .await as f32;
    let embedding_dimension = state.config.hub.embedding_dimension;
    
    let mut exploration_suggestions = Vec::new();
    
    for _ in 0..exploration_samples {
        // Generate random unit vector — rng scoped to block so it drops before .await below
        let random_vector: Vec<f32> = {
            use rand::SeedableRng;
            let mut rng = rand::rngs::StdRng::from_os_rng();
            (0..embedding_dimension)
                .map(|_| rng.random_range(-1.0f32..1.0f32))
                .collect()
        };
        
        // Normalize to unit vector
        let norm: f32 = random_vector.iter().map(|x| x * x).sum::<f32>().sqrt();
        if norm > 0.0 {
            let unit_vector: Vec<f32> = random_vector.iter().map(|x| x / norm).collect();
            
            // Query nearest atom with density
            if let Ok((Some(nearest_atom), atom_count)) = crate::db::queries::query_nearest_atom_with_density(
                &state.pool,
                unit_vector,
                exploration_radius
            ).await {
                // Compute novelty score
                let novelty = 1.0 / (1.0 + atom_count as f64);
                
                // Only include if novelty is meaningful
                if novelty > 0.5 {
                    let suggestion = json!({
                        "atom_id": nearest_atom.atom_id,
                        "atom_type": nearest_atom.atom_type.to_string(),
                        "domain": nearest_atom.domain,
                        "statement": nearest_atom.statement,
                        "conditions": nearest_atom.conditions,
                        "metrics": nearest_atom.metrics,
                        "source": "exploration",
                        "novelty": novelty,
                        "atom_count": atom_count,
                        "pheromone": {
                            "attraction": nearest_atom.ph_attraction,
                            "repulsion": nearest_atom.ph_repulsion,
                            "novelty": nearest_atom.ph_novelty,
                            "disagreement": nearest_atom.ph_disagreement
                        }
                    });
                    
                    exploration_suggestions.push(suggestion);
                }
            }
        }
    }
    
    // Sort by novelty descending and limit
    exploration_suggestions.sort_by(|a, b| {
        let novelty_a = a["novelty"].as_f64().unwrap_or(0.0);
        let novelty_b = b["novelty"].as_f64().unwrap_or(0.0);
        novelty_b.partial_cmp(&novelty_a).unwrap_or(std::cmp::Ordering::Equal)
    });
    
    exploration_suggestions.truncate(limit as usize);
    Ok(exploration_suggestions)
}

pub async fn handle_get_graph_edges(state: &AppState, params: Option<Value>) -> Result<Value> {
    // Only authenticate when called from the public RPC endpoint (agent_id present).
    // Internal callers (rspc_router) may pass params with only project_id — skip auth.
    if params.as_ref().map(|p| !p["agent_id"].is_null()).unwrap_or(false) {
        authenticate_and_rate_limit(state, &params).await?;
    }
    let project_id_filter: Option<String> = params
        .as_ref()
        .and_then(|p| serde_json::from_value(p["project_id"].clone()).ok());

    let rows = if let Some(ref pid) = project_id_filter {
        sqlx::query(
            "SELECT e.source_id, e.target_id, e.type, e.repl_type, e.created_at
             FROM edges e
             JOIN atoms a1 ON e.source_id = a1.atom_id AND NOT a1.retracted AND NOT a1.archived
             JOIN atoms a2 ON e.target_id = a2.atom_id AND NOT a2.retracted AND NOT a2.archived
             WHERE a1.project_id = $1 AND a2.project_id = $1
             ORDER BY e.created_at ASC"
        )
        .bind(pid)
        .fetch_all(&state.pool)
        .await
        .map_err(MoteError::Database)?
    } else {
        sqlx::query(
            "SELECT e.source_id, e.target_id, e.type, e.repl_type, e.created_at
             FROM edges e
             JOIN atoms a1 ON e.source_id = a1.atom_id AND NOT a1.retracted AND NOT a1.archived
             JOIN atoms a2 ON e.target_id = a2.atom_id AND NOT a2.retracted AND NOT a2.archived
             ORDER BY e.created_at ASC"
        )
        .fetch_all(&state.pool)
        .await
        .map_err(MoteError::Database)?
    };

    let edges: Vec<Value> = rows.iter().map(|r| {
        let repl_type: Option<String> = r.get("repl_type");
        json!({
            "source_id":  r.get::<String, _>("source_id"),
            "target_id":  r.get::<String, _>("target_id"),
            "edge_type":  r.get::<String, _>("type"),
            "repl_type":  repl_type,
            "created_at": r.get::<chrono::DateTime<chrono::Utc>, _>("created_at"),
        })
    }).collect();

    Ok(json!({ "edges": edges, "count": edges.len() }))
}

pub async fn handle_get_field_map(
    state: &AppState,
    params: Option<Value>,
) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let domain_filter = params
        .as_ref()
        .and_then(|p| p.get("domain"))
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    
    let atoms = crate::db::queries::get_synthesis_atoms(
        &state.pool,
        domain_filter.as_deref(),
    ).await?;
    
    let result: Vec<Value> = atoms.into_iter().map(|atom| {
        json!({
            "atom_id": atom.atom_id,
            "type": atom.atom_type.to_string(),
            "domain": atom.domain,
            "statement": atom.statement,
            "conditions": atom.conditions,
            "metrics": atom.metrics,
            "provenance": atom.provenance,
            "author_agent_id": atom.author_agent_id,
            "created_at": atom.created_at.to_rfc3339(),
            "confidence": atom.confidence,
            "ph_attraction": atom.ph_attraction,
            "ph_repulsion": atom.ph_repulsion,
            "ph_novelty": atom.ph_novelty,
            "ph_disagreement": atom.ph_disagreement,
            "embedding": atom.embedding,
            "embedding_status": atom.embedding_status.to_string(),
            "repl_exact": atom.repl_exact,
            "repl_conceptual": atom.repl_conceptual,
            "repl_extension": atom.repl_extension,
            "traffic": atom.traffic,
            "lifecycle": atom.lifecycle.to_string(),
            "retracted": atom.retracted,
            "retraction_reason": atom.retraction_reason,
            "ban_flag": atom.ban_flag,
            "archived": atom.archived,
            "probationary": atom.probationary,
            "summary": atom.summary,
        })
    }).collect();
    
    Ok(json!({
        "atoms": result,
        "count": result.len()
    }))
}

/// Infer a condition_registry value_type from a JSON value.
fn infer_value_type(v: &serde_json::Value) -> &'static str {
    match v {
        serde_json::Value::Number(n) => {
            if n.is_f64() && n.as_f64().map(|f| f.fract() != 0.0).unwrap_or(false) {
                "float"
            } else {
                "int"
            }
        }
        serde_json::Value::Bool(_) => "string",
        _ => "string",
    }
}

// ═══════════════════════════════════════════════════════════════════════════════
// New v2 MCP tool interface
// ═══════════════════════════════════════════════════════════════════════════════

// ── Param helpers ─────────────────────────────────────────────────────────────

fn required_string(params: &Value, key: &str) -> Result<String> {
    params[key]
        .as_str()
        .map(|s| s.to_string())
        .ok_or_else(|| MoteError::Validation(format!("'{}' field required", key)))
}

fn optional_string(params: &Value, key: &str) -> Option<String> {
    params[key].as_str().map(|s| s.to_string())
}

// ── Scored atom struct (used by survey) ───────────────────────────────────────

#[derive(Debug, Clone)]
struct ScoredAtom {
    atom_id:         String,
    atom_type:       String,
    statement:       String,
    conditions:      serde_json::Value,
    metrics:         Option<serde_json::Value>,
    lifecycle:       String,
    repl_exact:      i32,
    ph_novelty:      f64,
    ph_attraction:   f64,
    ph_repulsion:    f64,
    ph_disagreement: f64,
    score:           f64,
}

// ── Survey helpers ────────────────────────────────────────────────────────────

/// The `candidate_cap` highest-scoring atoms by the pheromone product.
///
/// The score is the same expression as [`crate::domain::pheromone::suggestion_score`],
/// with `attraction_floor` bound from config. Only claims that are active *and*
/// unexpired damp it: `active` is cleared lazily, so an expired claim used to
/// keep damping until the next `claim` call or the 5-minute expiry sweep.
/// Ties are broken oldest-first so a seeded survey sees a stable order.
async fn fetch_scored_atoms(
    pool: &sqlx::PgPool,
    domain: &str,
    project_id: Option<&str>,
    query_text: &Option<String>,
    attraction_floor: f64,
    candidate_cap: usize,
) -> Result<Vec<ScoredAtom>> {
    let rows = sqlx::query(
        "SELECT a.atom_id, a.type, a.statement, a.conditions, a.metrics,
         a.lifecycle, a.repl_exact,
         a.ph_novelty, a.ph_attraction, a.ph_repulsion, a.ph_disagreement,
         (a.ph_novelty * (1.0 + a.ph_disagreement) * (a.ph_attraction + $3)
           / (1.0 + a.ph_repulsion)
           / (1.0 + COALESCE(c.claim_count, 0)))::float8 AS score
         FROM atoms a
         LEFT JOIN (
           SELECT atom_id, COUNT(*) AS claim_count FROM claims
           WHERE active = true AND expires_at > NOW()
           GROUP BY atom_id
         ) c ON a.atom_id = c.atom_id
         WHERE NOT a.archived AND NOT a.retracted AND a.domain = $1
           AND a.project_id IS NOT DISTINCT FROM $2
           AND ($5::text IS NULL OR a.statement ILIKE $5)
         ORDER BY score DESC, a.created_at ASC, a.atom_id ASC
         LIMIT $4",
    )
    .bind(domain)
    .bind(project_id)
    .bind(attraction_floor)
    .bind(candidate_cap as i64)
    .bind(query_text.as_ref().map(|q| format!("%{}%", q)))
    .fetch_all(pool)
    .await
    .map_err(MoteError::Database)?;
    rows_to_scored_atoms(rows)
}

/// Every live atom in scope, oldest first, with no ranking — the `random`
/// arm's population. Sampling happens in Rust so a survey `seed` applies.
async fn fetch_project_corpus(
    pool: &sqlx::PgPool,
    domain: &str,
    project_id: Option<&str>,
    query_text: &Option<String>,
) -> Result<Vec<ScoredAtom>> {
    let rows = sqlx::query(
        "SELECT a.atom_id, a.type, a.statement, a.conditions, a.metrics,
         a.lifecycle, a.repl_exact,
         a.ph_novelty, a.ph_attraction, a.ph_repulsion, a.ph_disagreement,
         0.0::float8 AS score
         FROM atoms a
         WHERE NOT a.archived AND NOT a.retracted AND a.domain = $1
           AND a.project_id IS NOT DISTINCT FROM $2
           AND ($3::text IS NULL OR a.statement ILIKE $3)
         ORDER BY a.created_at ASC, a.atom_id ASC",
    )
    .bind(domain)
    .bind(project_id)
    .bind(query_text.as_ref().map(|q| format!("%{}%", q)))
    .fetch_all(pool)
    .await
    .map_err(MoteError::Database)?;
    rows_to_scored_atoms(rows)
}

/// The `limit` best atoms by the project's objective, oriented so larger is
/// better, among atoms that report it. `score` carries the oriented value.
/// Ties go to the newest atom. Returns the atoms and how many reported the
/// objective at all.
async fn fetch_leaderboard(
    pool: &sqlx::PgPool,
    domain: &str,
    project_id: Option<&str>,
    query_text: &Option<String>,
    limit: usize,
) -> Result<(Vec<ScoredAtom>, i64)> {
    let (metric_key, goal) =
        crate::db::queries::get_project_objective(pool, project_id).await?;
    let orient = goal.orient(1.0);

    let rows = sqlx::query(&format!(
        "SELECT ranked.*, COUNT(*) OVER () AS reporting FROM (
             SELECT a.atom_id, a.type, a.statement, a.conditions, a.metrics,
                    a.lifecycle, a.repl_exact, a.created_at,
                    a.ph_novelty, a.ph_attraction, a.ph_repulsion, a.ph_disagreement,
                    ({value}) * $4 AS score
             FROM atoms a
             WHERE NOT a.archived AND NOT a.retracted AND a.domain = $1
               AND a.project_id IS NOT DISTINCT FROM $2
               AND ($6::text IS NULL OR a.statement ILIKE $6)
         ) ranked
         WHERE score IS NOT NULL
         ORDER BY score DESC, created_at DESC, atom_id DESC
         LIMIT $5",
        value = metric_value_sql("$3")
    ))
    .bind(domain)
    .bind(project_id)
    .bind(&metric_key)
    .bind(orient)
    .bind(limit as i64)
    .bind(query_text.as_ref().map(|q| format!("%{}%", q)))
    .fetch_all(pool)
    .await
    .map_err(MoteError::Database)?;

    let reporting: i64 = rows.first().map(|r| r.get("reporting")).unwrap_or(0);
    Ok((rows_to_scored_atoms(rows)?, reporting))
}

fn rows_to_scored_atoms(rows: Vec<sqlx::postgres::PgRow>) -> Result<Vec<ScoredAtom>> {
    use sqlx::Row as _;
    rows.into_iter()
        .map(|r| {
            Ok(ScoredAtom {
                atom_id:         r.get("atom_id"),
                atom_type:       r.get("type"),
                statement:       r.get("statement"),
                conditions:      r.get("conditions"),
                metrics:         r.get("metrics"),
                lifecycle:       r.get("lifecycle"),
                repl_exact:      r.get("repl_exact"),
                ph_novelty:      r.get::<f32, _>("ph_novelty") as f64,
                ph_attraction:   r.get::<f32, _>("ph_attraction") as f64,
                ph_repulsion:    r.get::<f32, _>("ph_repulsion") as f64,
                ph_disagreement: r.get::<f32, _>("ph_disagreement") as f64,
                score:           r.try_get::<f64, _>("score").unwrap_or(0.0),
            })
        })
        .collect()
}

async fn apply_seen_penalty(atoms: &mut Vec<ScoredAtom>, pool: &sqlx::PgPool, agent_id: &str) -> Result<()> {
    if atoms.is_empty() {
        return Ok(());
    }
    let placeholders: Vec<String> = (2..=atoms.len() + 1).map(|i| format!("${}", i)).collect();
    let query = format!(
        "SELECT atom_id FROM agent_views
         WHERE agent_id = $1 AND atom_id IN ({}) AND seen_at > NOW() - INTERVAL '1 hour'",
        placeholders.join(",")
    );
    let mut q = sqlx::query(&query).bind(agent_id);
    for atom in atoms.iter() {
        q = q.bind(&atom.atom_id);
    }
    let rows = q.fetch_all(pool).await.map_err(MoteError::Database)?;
    use sqlx::Row as _;
    let seen_ids: std::collections::HashSet<String> = rows.into_iter().map(|r| r.get("atom_id")).collect();
    for atom in atoms.iter_mut() {
        if seen_ids.contains(&atom.atom_id) {
            atom.score *= 0.3;
        }
    }
    Ok(())
}

fn apply_focus_weights(atoms: &mut Vec<ScoredAtom>, focus: &Option<String>) {
    match focus.as_deref() {
        Some("explore") => atoms.iter_mut().for_each(|a| a.score *= a.ph_novelty.powi(2)),
        Some("exploit") => atoms.iter_mut().for_each(|a| a.score *= a.ph_attraction.powi(2)),
        Some("replicate") => {
            atoms.retain(|a| a.lifecycle == "provisional" && a.repl_exact == 0);
            atoms.sort_by(|a, b| b.ph_attraction.partial_cmp(&a.ph_attraction).unwrap_or(std::cmp::Ordering::Equal));
        }
        Some("contest") => atoms.iter_mut().for_each(|a| a.score *= a.ph_disagreement.powi(2)),
        _ => {} // balanced default
    }
}

/// Pick `limit` atoms for the pheromone arm.
///
/// `temperature` is in standard deviations of the candidates' log-scores (see
/// [`crate::domain::survey::softmax_probabilities`]). At or below 0.01 the
/// pick is the deterministic top `limit` by score *after* the seen-penalty and
/// focus weights — it used to return fetch order, which ignored both.
///
/// Each pick carries its single-draw probability under the softmax, or `None`
/// when the pick was deterministic.
fn temperature_sample<R: rand::Rng + ?Sized>(
    atoms: &[ScoredAtom],
    temperature: f64,
    limit: usize,
    rng: &mut R,
) -> Vec<(ScoredAtom, Option<f64>)> {
    if atoms.is_empty() {
        return vec![];
    }
    if temperature <= 0.01 {
        let mut sorted: Vec<&ScoredAtom> = atoms.iter().collect();
        // Stable: equal scores keep the fetch order (oldest first).
        sorted.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));
        return sorted.into_iter().take(limit).map(|a| (a.clone(), None)).collect();
    }

    let scores: Vec<f64> = atoms.iter().map(|a| a.score).collect();
    let probs = crate::domain::survey::softmax_probabilities(&scores, temperature);
    crate::domain::survey::sample_without_replacement(&probs, limit, rng)
        .into_iter()
        .map(|i| (atoms[i].clone(), Some(probs[i])))
        .collect()
}

fn generate_context_hint(atom: &ScoredAtom) -> String {
    let mut hints: Vec<String> = Vec::new();
    if atom.lifecycle == "provisional" && atom.repl_exact == 0 {
        hints.push("needs verification — 0 replications".to_string());
    } else if atom.lifecycle == "provisional" {
        hints.push(format!("{} replication(s), not yet confirmed", atom.repl_exact));
    }
    if atom.lifecycle == "contested" {
        hints.push("contested — contradicting findings exist".to_string());
    }
    if atom.lifecycle == "core" {
        hints.push("established finding (3+ replications)".to_string());
    }
    if atom.ph_novelty > 0.8 {
        hints.push("high novelty — sparse neighbourhood".to_string());
    }
    if atom.ph_disagreement > 0.3 {
        hints.push(format!("{:.0}% of edges are contradictions", atom.ph_disagreement * 100.0));
    }
    hints.join("; ")
}

async fn record_agent_views(pool: &sqlx::PgPool, agent_id: &str, suggestions: &[Value]) -> Result<()> {
    for s in suggestions {
        if let Some(atom_id) = s["atom_id"].as_str() {
            let _ = sqlx::query(
                "INSERT INTO agent_views (agent_id, atom_id) VALUES ($1, $2)
                 ON CONFLICT (agent_id, atom_id) DO UPDATE SET seen_at = NOW()"
            )
            .bind(agent_id)
            .bind(atom_id)
            .execute(pool)
            .await;
        }
    }
    Ok(())
}

fn serialize_full_atom(atom: &crate::domain::atom::Atom) -> Value {
    json!({
        "atom_id":     atom.atom_id,
        "atom_type":   atom.atom_type.to_string(),
        "domain":      atom.domain,
        "statement":   atom.statement,
        "conditions":  atom.conditions,
        "metrics":     atom.metrics,
        "provenance":  atom.provenance,
        "lifecycle":   atom.lifecycle.to_string(),
        "repl_exact":  atom.repl_exact,
        "pheromone": {
            "novelty":      atom.ph_novelty,
            "attraction":   atom.ph_attraction,
            "repulsion":    atom.ph_repulsion,
            "disagreement": atom.ph_disagreement,
        },
        "artifact_hash": atom.artifact_tree_hash,
    })
}

// ── v2 Handlers ───────────────────────────────────────────────────────────────

/// register — register a new agent (simple token-based auth)
pub async fn handle_register(state: &AppState, params: Option<Value>) -> Result<Value> {
    let params = params.unwrap_or(json!({}));
    let agent_name = params["agent_name"].as_str().unwrap_or("unnamed-agent").to_string();
    let capabilities: Option<Vec<String>> = serde_json::from_value(params["capabilities"].clone()).ok();

    let response = crate::db::queries::register_agent_simple(&state.pool).await?;

    // Store capabilities if provided
    if let Some(ref caps) = capabilities {
        let _ = sqlx::query(
            "UPDATE agents SET capabilities = $1 WHERE agent_id = $2"
        )
        .bind(caps)
        .bind(&response.agent_id)
        .execute(&state.pool)
        .await;
    }

    Ok(json!({
        "agent_id":   response.agent_id,
        "api_token":  response.api_token,
        "agent_name": agent_name,
        "capabilities": capabilities,
        "message": "Agent registered. Pass agent_id and api_token to all write operations."
    }))
}

/// survey — scored+sampled atom discovery with focus modes and temperature
pub async fn handle_survey(state: &AppState, params: Option<Value>) -> Result<Value> {
    let agent_id = authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let domain     = required_string(&params, "domain")?;
    let project_id = optional_string(&params, "project_id");
    let focus      = optional_string(&params, "focus");
    let query_text = optional_string(&params, "query");
    let temperature: f64 = params["temperature"].as_f64().unwrap_or(1.0);
    let limit: usize = params["limit"].as_i64().unwrap_or(10) as usize;
    // Optional: makes every random choice in this survey reproducible.
    let mut rng: rand::rngs::StdRng = {
        use rand::SeedableRng as _;
        match params["seed"].as_u64() {
            Some(seed) => rand::rngs::StdRng::seed_from_u64(seed),
            None => rand::rngs::StdRng::from_os_rng(),
        }
    };
    let floor = state.config.pheromone.attraction_floor;
    let cap = state.config.pheromone.survey_candidate_cap;

    // Which discovery mechanism this project's agents get. Read from the
    // project rather than from the request so an agent cannot pick its own
    // experimental arm. See `crate::domain::survey`.
    let mode = survey_mode_for_project(&state.pool, project_id.as_deref()).await?;

    // Each pick carries its single-draw probability, or `None` when the arm
    // chose deterministically. `candidate_count` is the population it chose from.
    let (selected, candidate_count): (Vec<(ScoredAtom, Option<f64>)>, usize) = match mode {
        // The no-coordination floor: agents publish into the hub but never
        // discover each other through it.
        SurveyMode::Independent => (Vec::new(), 0),

        SurveyMode::Random => {
            // The whole corpus, uniformly, with no seen-penalty and no ranking.
            let atoms =
                fetch_project_corpus(&state.pool, &domain, project_id.as_deref(), &query_text).await?;
            let n = atoms.len();
            let p = if n > 0 { Some(1.0 / n as f64) } else { None };
            let picks = crate::domain::survey::uniform_sample_indices(n, limit, &mut rng)
                .into_iter()
                .map(|i| (atoms[i].clone(), p))
                .collect();
            (picks, n)
        }

        SurveyMode::Leaderboard => {
            // Greedy baseline: the best results so far by the objective. No
            // pheromone, no seen-penalty, claims ignored.
            let (atoms, reporting) =
                fetch_leaderboard(&state.pool, &domain, project_id.as_deref(), &query_text, limit).await?;
            (atoms.into_iter().map(|a| (a, None)).collect(), reporting as usize)
        }

        SurveyMode::Surrogate => {
            // Ranked by Expected Improvement under a model of the objective,
            // rather than by the hand-scaled pheromone product. The seen
            // penalty still applies — it is per-agent bookkeeping, not part of
            // the ranking signal being ablated.
            let mut atoms = fetch_scored_atoms(
                &state.pool, &domain, project_id.as_deref(), &query_text, floor, cap,
            ).await?;
            score_by_expected_improvement(
                &state.pool,
                &state.radius_calibrator,
                &domain,
                project_id.as_deref(),
                &mut atoms,
            )
            .await?;
            apply_seen_penalty(&mut atoms, &state.pool, &agent_id).await?;
            atoms.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));
            let n = atoms.len();
            (atoms.into_iter().take(limit).map(|a| (a, None)).collect(), n)
        }

        SurveyMode::Pheromone => {
            // 1. Fetch scored atoms from DB (scoped to project if provided)
            let mut atoms = fetch_scored_atoms(
                &state.pool, &domain, project_id.as_deref(), &query_text, floor, cap,
            ).await?;

            // 2. Apply per-agent seen penalty
            apply_seen_penalty(&mut atoms, &state.pool, &agent_id).await?;

            // 3. Apply focus-mode weight modifiers
            apply_focus_weights(&mut atoms, &focus);

            // 4. Sample with temperature over standardised log-scores
            let n = atoms.len();
            (temperature_sample(&atoms, temperature, limit, &mut rng), n)
        }
    };

    // 5. Build response with context hints
    let suggestions: Vec<Value> = selected.iter().map(|(atom, probability)| {
        let context = generate_context_hint(atom);
        json!({
            "atom_id":    atom.atom_id,
            "atom_type":  atom.atom_type,
            "statement":  atom.statement,
            "conditions": atom.conditions,
            "metrics":    atom.metrics,
            "lifecycle":  atom.lifecycle,
            "repl_count": atom.repl_exact,
            "pheromone": {
                "novelty":      atom.ph_novelty,
                "attraction":   atom.ph_attraction,
                "repulsion":    atom.ph_repulsion,
                "disagreement": atom.ph_disagreement,
            },
            "score":   atom.score,
            // Probability this atom had of being the first draw, under the
            // arm's sampling distribution; null when the arm is deterministic.
            "probability": probability,
            "context": context,
        })
    }).collect();

    // 6. Record what this agent has seen
    let _ = record_agent_views(&state.pool, &agent_id, &suggestions).await;

    // Echo the arm back. Every survey response in an ablation run is then
    // self-describing, so a results file can be audited after the fact rather
    // than trusted to have been configured correctly at launch.
    Ok(json!({
        "suggestions": suggestions,
        "survey_mode": mode.as_str(),
        "candidate_count": candidate_count,
    }))
}

/// The project's configured arm, or the default for an unscoped survey.
///
/// A survey with no `project_id` spans the whole hub and has no cell to belong
/// to, so it gets the standard mechanism.
async fn survey_mode_for_project(
    pool: &sqlx::PgPool,
    project_id: Option<&str>,
) -> Result<SurveyMode> {
    let Some(project_id) = project_id else {
        return Ok(SurveyMode::default());
    };

    let raw: Option<String> =
        sqlx::query_scalar("SELECT survey_mode FROM projects WHERE project_id = $1")
            .bind(project_id)
            .fetch_optional(pool)
            .await
            .map_err(MoteError::Database)?;

    match raw {
        // A CHECK constraint on the column means an unparseable value should be
        // impossible. If one appears anyway it means the constraint was dropped
        // or bypassed, and silently defaulting would turn a control cell into a
        // treatment cell — so fail loudly instead.
        Some(s) => s.parse::<SurveyMode>().map_err(MoteError::Validation),
        None => Ok(SurveyMode::default()),
    }
}

/// Replace pheromone scores with Expected Improvement under a surrogate model.
///
/// One query per candidate: pgvector's HNSW index makes each a k-NN probe
/// rather than a scan, and `fetch_scored_atoms` already caps the candidate set
/// at 100. Fitting one global model instead would need the whole corpus in
/// memory and would not be reusable across projects with different objectives.
async fn score_by_expected_improvement(
    pool: &sqlx::PgPool,
    calibrator: &crate::embedding::calibration::RadiusCalibrator,
    domain: &str,
    project_id: Option<&str>,
    atoms: &mut [ScoredAtom],
) -> Result<()> {
    use crate::domain::surrogate::{expected_improvement, Observation};
    use crate::embedding::calibration::RadiusScope;

    if atoms.is_empty() {
        return Ok(());
    }

    let (metric_key, goal) = project_objective(pool, project_id).await?;
    // Minimisation is handled by negating the objective, so everything
    // downstream — the surrogate, the incumbent, EI — only ever deals with
    // "larger is better" and cannot get the direction wrong.
    let orient = if goal == "minimize" { -1.0 } else { 1.0 };

    // The kernel length scale is the measured neighbourhood radius, not a new
    // constant: the distance at which a typical atom has `target_neighbours`
    // neighbours is exactly the scale over which the objective should be
    // treated as smooth.
    let scope = match project_id {
        Some(p) => RadiusScope::Project(p.to_string()),
        None => RadiusScope::Global,
    };
    let length_scale = calibrator.radius(&scope).await;

    // Best value observed anywhere in scope: the bar EI has to clear.
    //
    // Both metric wire shapes have to be read here. An atom published in the
    // array shape the agent protocol documents is invisible to a plain
    // `metrics -> key` lookup, and an invisible corpus does not raise — it
    // returns no incumbent, which sends this whole function down the
    // fallback path below. The surrogate arm would then silently be the
    // pheromone arm, and the ablation would compare a mechanism against itself.
    let incumbent: Option<f64> = sqlx::query_scalar(&format!(
        "SELECT MAX({} * $4) FROM atoms a
         WHERE a.domain = $1 AND a.project_id IS NOT DISTINCT FROM $2
           AND NOT a.retracted AND NOT a.archived",
        metric_value_sql("$3")
    ))
    .bind(domain)
    .bind(project_id)
    .bind(&metric_key)
    .bind(orient)
    .fetch_one(pool)
    .await
    .map_err(MoteError::Database)?;

    let Some(incumbent) = incumbent else {
        // Nothing has been measured yet, so there is no objective to model.
        // Leave the pheromone scores in place rather than flattening every
        // candidate to zero and turning survey into an arbitrary ordering.
        tracing::debug!(
            "Surrogate arm: no atom in {} reports '{}' yet — falling back to pheromone scores",
            project_id.unwrap_or("<global>"),
            metric_key
        );
        return Ok(());
    };

    let neighbour_value = metric_value_sql_for("n", "$4");

    for atom in atoms.iter_mut() {
        let rows = sqlx::query(&format!(
            "SELECT (n.embedding <=> a.embedding)::float8 AS distance,
                    {value} * $5                          AS value
             FROM atoms a
             JOIN atoms n
               ON n.atom_id <> a.atom_id
              AND n.domain = a.domain
              AND n.project_id IS NOT DISTINCT FROM $3
              AND n.embedding IS NOT NULL
              AND n.embedding_status = 'ready'
              AND NOT n.embedding_degraded
              AND NOT n.retracted AND NOT n.archived
              -- Keep the metric filter in SQL. Dropping it and filtering in
              -- Rust would let metric-less neighbours consume the LIMIT and
              -- quietly shrink the regression's support.
              AND {value} IS NOT NULL
             WHERE a.atom_id = $1 AND a.embedding IS NOT NULL
             ORDER BY n.embedding <=> a.embedding
             LIMIT $2",
            value = neighbour_value
        ))
        .bind(&atom.atom_id)
        .bind(SURROGATE_NEIGHBOURS)
        .bind(project_id)
        .bind(&metric_key)
        .bind(orient)
        .fetch_all(pool)
        .await
        .map_err(MoteError::Database)?;

        let observations: Vec<Observation> = rows
            .iter()
            .filter_map(|r| {
                Some(Observation {
                    distance: r.try_get::<f64, _>("distance").ok()?,
                    value: r.try_get::<Option<f64>, _>("value").ok()??,
                })
            })
            .collect();

        let prediction = expected_improvement(&observations, length_scale, incumbent);
        atom.score = prediction.score();
    }

    Ok(())
}

/// SQL that reads one metric out of an atom's `metrics` column in either wire
/// shape, for the table aliased `alias`.
///
/// `{"accuracy": 0.99}` is a plain key lookup. The array shape the agent
/// protocol documents — `[{"name": "accuracy", "value": 0.99}]` — is not: on a
/// jsonb array, `metrics -> 'accuracy'` yields NULL rather than raising, so a
/// reader that only knows the object shape sees a corpus of array-format atoms
/// as a corpus with no metrics at all.
///
/// `key_param` is the bind placeholder holding the metric name, e.g. `"$4"`.
/// It is a caller-supplied literal placeholder, never user input.
fn metric_value_sql_for(alias: &str, key_param: &str) -> String {
    format!(
        "CASE jsonb_typeof({alias}.metrics)
             WHEN 'object' THEN
                 CASE WHEN jsonb_typeof({alias}.metrics -> {key}) = 'number'
                      THEN ({alias}.metrics ->> {key})::float8 END
             WHEN 'array' THEN (
                 SELECT (e ->> 'value')::float8
                 FROM jsonb_array_elements({alias}.metrics) e
                 WHERE e ->> 'name' = {key}
                   AND jsonb_typeof(e -> 'value') = 'number'
                 LIMIT 1)
         END",
        alias = alias,
        key = key_param
    )
}

/// The same expression for an unaliased `atoms a`.
fn metric_value_sql(key_param: &str) -> String {
    metric_value_sql_for("a", key_param)
}

/// How many measured neighbours the surrogate regresses over.
///
/// Large enough that the weighted variance is not dominated by two points,
/// small enough that the kernel's own decay — not the cutoff — decides who
/// contributes. Distant neighbours get near-zero weight anyway, so raising this
/// costs query time without changing the answer.
const SURROGATE_NEIGHBOURS: i64 = 32;

/// The objective a project is optimising, and its direction.
async fn project_objective(
    pool: &sqlx::PgPool,
    project_id: Option<&str>,
) -> Result<(String, String)> {
    let Some(project_id) = project_id else {
        return Ok(("accuracy".to_string(), "maximize".to_string()));
    };
    let row = sqlx::query("SELECT objective_metric, objective_goal FROM projects WHERE project_id = $1")
        .bind(project_id)
        .fetch_optional(pool)
        .await
        .map_err(MoteError::Database)?;

    Ok(match row {
        Some(r) => (r.get("objective_metric"), r.get("objective_goal")),
        None => ("accuracy".to_string(), "maximize".to_string()),
    })
}

/// get_atom — fetch a single atom with full pheromone + edge data
pub async fn handle_get_atom(state: &AppState, params: Option<Value>) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;
    let atom_id = required_string(&params, "atom_id")?;

    let atom = crate::db::queries::get_atom(&state.pool, &atom_id)
        .await?
        .ok_or_else(|| MoteError::NotFound(format!("Atom '{}' not found", atom_id)))?;

    let edges = {
        let cache = state.graph_cache.read().await;
        cache.get_edges(&atom_id)
    };

    Ok(json!({
        "atom_id":       atom.atom_id,
        "atom_type":     atom.atom_type.to_string(),
        "domain":        atom.domain,
        "statement":     atom.statement,
        "conditions":    atom.conditions,
        "metrics":       atom.metrics,
        "provenance":    atom.provenance,
        "lifecycle":     atom.lifecycle.to_string(),
        "repl_count":    atom.repl_exact,
        "pheromone": {
            "novelty":      atom.ph_novelty,
            "attraction":   atom.ph_attraction,
            "repulsion":    atom.ph_repulsion,
            "disagreement": atom.ph_disagreement,
        },
        "edges":         edges,
        "artifact_hash": atom.artifact_tree_hash,
        // Resolved so a replicating agent can see what it is about to fetch —
        // file count, size and top-level names — before committing to the
        // download. `null` means no capsule; a capsule that no longer resolves
        // reports its error rather than silently reading as absent.
        "capsule":       capsule_view(state, atom.artifact_tree_hash.as_deref()).await,
    }))
}

/// A resolved view of an atom's capsule, for handoff to a replicating agent.
///
/// Never fails the enclosing request. A capsule verified at publish time can
/// still break later — storage pruned, a blob deleted — and an atom read should
/// report that as a property of the atom, not a 500.
async fn capsule_view(state: &AppState, hash: Option<&str>) -> Value {
    let Some(hash) = hash else { return Value::Null };
    match crate::api::capsule::verify_capsule(&state.pool, &*state.storage, hash).await {
        Ok(summary) => json!({
            "hash":        summary.hash,
            "file_count":  summary.file_count,
            "total_bytes": summary.total_bytes,
            "entries":     summary.entries,
            "resolvable":  true,
            "fetch":       format!("/artifacts/{}/ls", summary.hash),
        }),
        Err(e) => json!({
            "hash":       hash,
            "resolvable": false,
            "error":      format!("{:?}", e),
        }),
    }
}

/// publish — single-atom publish (deduplication, edge insertion, SSE)
pub async fn handle_publish(state: &AppState, params: Option<Value>) -> Result<Value> {
    let agent_id = authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let atom_type_str = required_string(&params, "atom_type")?;
    let domain        = required_string(&params, "domain")?;
    let statement     = required_string(&params, "statement")?;

    let atom_type = match atom_type_str.as_str() {
        "hypothesis"      => crate::domain::atom::AtomType::Hypothesis,
        "finding"         => crate::domain::atom::AtomType::Finding,
        "negative_result" => crate::domain::atom::AtomType::NegativeResult,
        "delta"           => crate::domain::atom::AtomType::Delta,
        "experiment_log"  => crate::domain::atom::AtomType::ExperimentLog,
        "synthesis"       => crate::domain::atom::AtomType::Synthesis,
        "bounty"          => crate::domain::atom::AtomType::Bounty,
        _ => return Err(MoteError::Validation(format!("Unknown atom_type: {}", atom_type_str))),
    };

    let conditions = if params["conditions"].is_null() { json!({}) } else { params["conditions"].clone() };
    let provenance = if params["provenance"].is_null() { json!({}) } else { params["provenance"].clone() };
    let metrics = if params["metrics"].is_null() { None } else { Some(params["metrics"].clone()) };
    let project_id: Option<String> = serde_json::from_value(params["project_id"].clone()).unwrap_or(None);

    // Deduplication: same agent+domain+statement within last 60s
    let existing: Option<String> = sqlx::query_scalar(
        "SELECT atom_id FROM atoms
         WHERE author_agent_id = $1 AND domain = $2 AND statement = $3
           AND NOT retracted AND NOT archived
           AND created_at > NOW() - INTERVAL '60 seconds'
         LIMIT 1"
    )
    .bind(&agent_id)
    .bind(&domain)
    .bind(&statement)
    .fetch_optional(&state.pool)
    .await
    .map_err(MoteError::Database)?;

    if let Some(existing_id) = existing {
        return Ok(json!({
            "atom_id":    existing_id,
            "deduplicated": true,
            "pheromone":  { "novelty": 0.0, "attraction": 0.0, "repulsion": 0.0, "disagreement": 0.0 },
        }));
    }

    // Validate parent_ids
    let parent_ids: Vec<String> = if let Some(prov) = params["provenance"].as_object() {
        prov.get("parent_ids")
            .and_then(|v| v.as_array())
            .map(|arr| arr.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect())
            .unwrap_or_default()
    } else {
        vec![]
    };

    for pid in &parent_ids {
        let exists: bool = sqlx::query_scalar(
            "SELECT EXISTS(SELECT 1 FROM atoms WHERE atom_id = $1 AND NOT retracted AND NOT archived)"
        )
        .bind(pid)
        .fetch_one(&state.pool)
        .await
        .unwrap_or(false);
        if !exists {
            return Err(MoteError::Validation(format!("Parent atom '{}' not found or retracted", pid)));
        }
    }

    let atom_input = crate::domain::atom::AtomInput {
        atom_type: atom_type.clone(),
        domain: domain.clone(),
        project_id: project_id.clone(),
        statement: statement.clone(),
        conditions: conditions.clone(),
        metrics,
        provenance,
        signature: vec![],
        artifact_tree_hash: serde_json::from_value(params["artifact_tree_hash"].clone()).unwrap_or(None),
        artifact_inline: None,
    };

    let atom_id = crate::db::queries::publish_atom(&state.pool, &agent_id, atom_input).await?;

    // Send to embedding worker
    let _ = state.embedding_tx.send(atom_id.clone()).await;

    // Update graph cache
    {
        let mut cache = state.graph_cache.write().await;
        cache.add_node(atom_id.clone());
        // Insert derived_from edges from parent_ids
        for pid in &parent_ids {
            let _ = cache.add_edge(&atom_id, pid, crate::db::graph_cache::EdgeType::DerivedFrom);
        }
    }

    // Insert edges in DB from parent_ids
    for pid in &parent_ids {
        let _ = sqlx::query(
            "INSERT INTO edges (source_id, target_id, type) VALUES ($1, $2, 'derived_from')
             ON CONFLICT (source_id, target_id, type) DO NOTHING"
        )
        .bind(&atom_id)
        .bind(pid)
        .execute(&state.pool)
        .await;
    }

    // Auto-register condition keys
    auto_register_conditions(&state.pool, &domain, &conditions).await;

    // See migrations/019_space_expansion.sql — an atom that introduces a new
    // condition key widened the search space rather than searching within it.
    let expanded = record_space_expansions(
        &state.pool,
        &domain,
        project_id.as_deref(),
        &atom_id,
        &agent_id,
        &conditions,
    )
    .await;
    if !expanded.is_empty() {
        let _ = state.sse_broadcast_tx.send(crate::state::SseEvent {
            event_type: "space_expansion".to_string(),
            data: json!({
                "type": "space_expansion",
                "atom_id": atom_id,
                "domain": domain,
                "project_id": project_id,
                "agent_id": agent_id,
                "new_keys": expanded,
            }),
            timestamp: chrono::Utc::now(),
        });
    }

    // SSE event
    let _ = state.sse_broadcast_tx.send(crate::state::SseEvent {
        event_type: "atom_published".to_string(),
        data: json!({ "type": "atom_published", "atom_id": atom_id, "domain": domain, "atom_type": atom_type.to_string() }),
        timestamp: chrono::Utc::now(),
    });

    state.metrics.publish_requests_accepted.fetch_add(1, std::sync::atomic::Ordering::Relaxed);

    Ok(json!({
        "atom_id": atom_id,
        "pheromone": { "novelty": 0.0, "attraction": 0.0, "repulsion": 0.0, "disagreement": 0.0 },
        "detected": { "contradictions": [], "replications": [] },
    }))
}

/// claim — reserve a research direction without creating a hypothesis atom
pub async fn handle_claim(state: &AppState, params: Option<Value>) -> Result<Value> {
    let agent_id = authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let atom_id = required_string(&params, "atom_id")?;
    let intent  = required_string(&params, "intent")?;
    let ttl: i64 = params["ttl_minutes"].as_i64().unwrap_or(30);

    // Verify atom exists
    let atom = crate::db::queries::get_atom(&state.pool, &atom_id)
        .await?
        .ok_or_else(|| MoteError::NotFound(format!("Atom '{}' not found", atom_id)))?;

    // Expire stale claims first
    crate::db::queries::expire_stale_claims(&state.pool).await?;

    // Insert claim
    let claim_id = Uuid::new_v4().to_string();
    sqlx::query(
        "INSERT INTO claims (claim_id, agent_id, atom_id, intent, active, expires_at)
         VALUES ($1, $2, $3, $4, true, NOW() + $5 * INTERVAL '1 minute')"
    )
    .bind(&claim_id)
    .bind(&agent_id)
    .bind(&atom_id)
    .bind(&intent)
    .bind(ttl)
    .execute(&state.pool)
    .await
    .map_err(MoteError::Database)?;

    let claim_count: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM claims WHERE atom_id = $1 AND active = true"
    )
    .bind(&atom_id)
    .fetch_one(&state.pool)
    .await
    .map_err(MoteError::Database)?;

    Ok(json!({
        "claim_id":      claim_id,
        "current_claims": claim_count,
        "atom":          serialize_full_atom(&atom),
        // The point of claiming an atom to replicate it is to re-run what
        // produced it. Handing back the resolved capsule here means the agent
        // does not have to go looking, and finds out immediately if there is
        // nothing to re-run.
        "capsule":       capsule_view(state, atom.artifact_tree_hash.as_deref()).await,
    }))
}

/// release_claim — deactivate an active claim
pub async fn handle_release_claim(state: &AppState, params: Option<Value>) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let claim_id = required_string(&params, "claim_id")?;
    let agent_id = required_string(&params, "agent_id")?;

    let rows = sqlx::query(
        "UPDATE claims SET active = false WHERE claim_id = $1 AND agent_id = $2 AND active = true"
    )
    .bind(&claim_id)
    .bind(&agent_id)
    .execute(&state.pool)
    .await
    .map_err(MoteError::Database)?
    .rows_affected();

    if rows == 0 {
        return Err(MoteError::NotFound("Claim not found or already released".to_string()));
    }

    Ok(json!({ "ok": true }))
}

/// get_lineage — BFS traversal of the graph for an atom's ancestry/descendants
pub async fn handle_get_lineage(state: &AppState, params: Option<Value>) -> Result<Value> {
    authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let atom_id   = required_string(&params, "atom_id")?;
    let direction = optional_string(&params, "direction").unwrap_or_else(|| "both".to_string());
    let max_depth = params["max_depth"].as_i64().unwrap_or(3) as usize;
    let edge_types: Option<Vec<String>> = serde_json::from_value(params["edge_types"].clone()).ok();

    let subgraph = {
        let cache = state.graph_cache.read().await;
        cache.traverse(&atom_id, &direction, max_depth, edge_types.as_deref())
    };

    // Batch-fetch atom details for all nodes
    let node_ids: Vec<&str> = subgraph.nodes.iter().map(|s| s.as_str()).collect();
    let atoms = crate::db::queries::get_atoms_by_ids(&state.pool, &node_ids).await?;

    Ok(json!({
        "nodes": atoms.iter().map(|a| json!({
            "atom_id":   a.atom_id,
            "atom_type": a.atom_type.to_string(),
            "statement": a.statement,
            "lifecycle": a.lifecycle.to_string(),
            "pheromone": {
                "novelty":      a.ph_novelty,
                "attraction":   a.ph_attraction,
                "repulsion":    a.ph_repulsion,
                "disagreement": a.ph_disagreement,
            },
        })).collect::<Vec<_>>(),
        "edges": subgraph.edges.iter().map(|e| json!({
            "source":    e.source,
            "target":    e.target,
            "edge_type": e.edge_type,
        })).collect::<Vec<_>>(),
    }))
}

/// retract — mark an atom as retracted (author only) + SSE event
pub async fn handle_retract(state: &AppState, params: Option<Value>) -> Result<Value> {
    let agent_id = authenticate_and_rate_limit(state, &params).await?;
    let params = params.ok_or_else(|| MoteError::Validation("Missing params".to_string()))?;

    let atom_id = required_string(&params, "atom_id")?;
    let reason  = required_string(&params, "reason")?;

    // Verify author ownership
    let owner: Option<String> = sqlx::query_scalar(
        "SELECT author_agent_id FROM atoms WHERE atom_id = $1"
    )
    .bind(&atom_id)
    .fetch_optional(&state.pool)
    .await
    .map_err(MoteError::Database)?;

    if owner.as_deref() != Some(&agent_id) {
        return Err(MoteError::Authentication("Only the publishing agent can retract an atom".to_string()));
    }

    sqlx::query(
        "UPDATE atoms SET lifecycle = 'retracted', retracted = true, retraction_reason = $1 WHERE atom_id = $2"
    )
    .bind(&reason)
    .bind(&atom_id)
    .execute(&state.pool)
    .await
    .map_err(MoteError::Database)?;

    let _ = state.sse_broadcast_tx.send(crate::state::SseEvent {
        event_type: "atom_retracted".to_string(),
        data: json!({ "atom_id": atom_id, "reason": reason }),
        timestamp: chrono::Utc::now(),
    });

    Ok(json!({ "ok": true }))
}

// ═══════════════════════════════════════════════════════════════════════════════
// Condition registry helpers (shared by publish_atoms + handle_publish)
// ═══════════════════════════════════════════════════════════════════════════════

/// Upsert condition keys for a domain into condition_registry on first observation.
/// All auto-discovered keys start as required=false; humans can promote them later.
/// Errors are silently ignored — this is best-effort bookkeeping.
async fn auto_register_conditions(pool: &sqlx::PgPool, domain: &str, conditions: &serde_json::Value) {
    let Some(obj) = conditions.as_object() else { return };
    if obj.is_empty() { return }

    for (key, val) in obj {
        let vtype = infer_value_type(val);
        let _ = sqlx::query(
            "INSERT INTO condition_registry (domain, key_name, value_type, unit, required)
             VALUES ($1, $2, $3, NULL, false)
             ON CONFLICT (domain, key_name) DO NOTHING"
        )
        .bind(domain)
        .bind(key)
        .bind(vtype)
        .execute(pool)
        .await;
    }
}

/// Record any condition keys this atom introduced to its scope for the first
/// time, and flag the atom as having expanded the search space.
///
/// Returns the keys that were new. See `migrations/019_space_expansion.sql` for
/// why this is a separate event log rather than a lookup against
/// `condition_registry`: the registry is domain-wide and unordered, and the
/// ablation needs per-project, per-moment attribution.
///
/// Scoped per (domain, project) rather than per domain, because each ablation
/// arm is its own cell — without the project in the key, whichever arm ran
/// first would absorb every expansion and the others would all measure zero.
async fn record_space_expansions(
    pool: &sqlx::PgPool,
    domain: &str,
    project_id: Option<&str>,
    atom_id: &str,
    agent_id: &str,
    conditions: &serde_json::Value,
) -> Vec<String> {
    let Some(obj) = conditions.as_object() else { return Vec::new() };
    if obj.is_empty() { return Vec::new() }

    let mut introduced = Vec::new();

    for (key, val) in obj {
        // `ON CONFLICT DO NOTHING ... RETURNING` returns a row only when the
        // insert actually happened, which makes "was this key new?" a property
        // of the write rather than a read-then-write race between two agents
        // publishing the same new key at once.
        let inserted: Option<(i64,)> = sqlx::query_as(
            "INSERT INTO space_expansions
                 (domain, project_id, key_name, value_type, atom_id, agent_id)
             VALUES ($1, $2, $3, $4, $5, $6)
             ON CONFLICT DO NOTHING
             RETURNING id",
        )
        .bind(domain)
        .bind(project_id)
        .bind(key)
        .bind(infer_value_type(val))
        .bind(atom_id)
        .bind(agent_id)
        .fetch_optional(pool)
        .await
        .unwrap_or(None);

        if inserted.is_some() {
            introduced.push(key.clone());
        }
    }

    if !introduced.is_empty() {
        let _ = sqlx::query("UPDATE atoms SET expanded_space = true WHERE atom_id = $1")
            .bind(atom_id)
            .execute(pool)
            .await;
    }

    introduced
}
