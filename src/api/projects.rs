use crate::db::queries;
use crate::error::MoteError;
use crate::state::AppState;
use axum::{
    extract::{Path, State},
    http::{header, HeaderMap, StatusCode},
    response::{IntoResponse, Json, Response},
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::sync::Arc;

// ── error mapping ─────────────────────────────────────────────────────────────

fn err(e: MoteError) -> (StatusCode, Json<Value>) {
    let status = match &e {
        MoteError::NotFound(_)     => StatusCode::NOT_FOUND,
        MoteError::Validation(_)   => StatusCode::BAD_REQUEST,
        MoteError::Conflict(_)     => StatusCode::CONFLICT,
        MoteError::Authentication(_) => StatusCode::UNAUTHORIZED,
        _ => StatusCode::INTERNAL_SERVER_ERROR,
    };
    (status, Json(json!({ "error": e.to_string() })))
}

// ── request bodies ────────────────────────────────────────────────────────────

#[derive(Deserialize)]
pub struct CreateProjectRequest {
    pub name: String,
    pub slug: String,
    pub description: Option<String>,
}

#[derive(Deserialize)]
pub struct SetRequirementsRequest {
    pub requirements: Value,
}

#[derive(Deserialize)]
pub struct SetSeedBountyRequest {
    pub seed_bounty: Value,
}

// ── filename validation ───────────────────────────────────────────────────────

fn validate_filename(filename: &str) -> Result<(), (StatusCode, Json<Value>)> {
    if filename.is_empty() || filename.len() > 255 {
        return Err((
            StatusCode::BAD_REQUEST,
            Json(json!({ "error": "filename must be between 1 and 255 characters" })),
        ));
    }
    if !filename
        .chars()
        .all(|c| c.is_alphanumeric() || matches!(c, '.' | '_' | '-'))
    {
        return Err((
            StatusCode::BAD_REQUEST,
            Json(json!({ "error": "filename may only contain letters, digits, '.', '_', and '-'" })),
        ));
    }
    Ok(())
}

// ── POST /projects ────────────────────────────────────────────────────────────

pub async fn create_project(
    State(state): State<Arc<AppState>>,
    Json(body): Json<CreateProjectRequest>,
) -> Result<(StatusCode, Json<Value>), (StatusCode, Json<Value>)> {
    let project = queries::create_project(
        &state.pool,
        &body.name,
        &body.slug,
        body.description.as_deref(),
    )
    .await
    .map_err(err)?;

    Ok((StatusCode::CREATED, Json(json!({
        "project_id":  project.project_id,
        "name":        project.name,
        "slug":        project.slug,
        "description": project.description,
        "created_at":  project.created_at,
    }))))
}

// ── GET /projects ─────────────────────────────────────────────────────────────

pub async fn list_projects(
    State(state): State<Arc<AppState>>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let projects = queries::list_projects(&state.pool).await.map_err(err)?;
    let total = projects.len();
    let items: Vec<Value> = projects
        .into_iter()
        .map(|p| json!({
            "project_id":  p.project_id,
            "name":        p.name,
            "slug":        p.slug,
            "description": p.description,
            "created_at":  p.created_at,
        }))
        .collect();

    Ok(Json(json!({ "projects": items, "total": total })))
}

// ── GET /projects/:project_id ─────────────────────────────────────────────────

pub async fn get_project(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let p = queries::get_project(&state.pool, &project_id).await.map_err(err)?;
    Ok(Json(json!({
        "project_id":  p.project_id,
        "name":        p.name,
        "slug":        p.slug,
        "description": p.description,
        "created_at":  p.created_at,
    })))
}

// ── DELETE /projects/:project_id ──────────────────────────────────────────────

pub async fn delete_project(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    queries::delete_project(&state.pool, &project_id).await.map_err(err)?;
    Ok(Json(json!({ "status": "deleted", "project_id": project_id })))
}

// ── PUT /projects/:project_id/protocol ───────────────────────────────────────

pub async fn set_protocol(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
    body: bytes::Bytes,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let text = String::from_utf8(body.to_vec()).map_err(|_| {
        (
            StatusCode::BAD_REQUEST,
            Json(json!({ "error": "protocol must be valid UTF-8" })),
        )
    })?;

    queries::set_protocol(&state.pool, &project_id, &text)
        .await
        .map_err(err)?;

    Ok(Json(json!({ "project_id": project_id, "updated": true })))
}

// ── GET /projects/:project_id/protocol ───────────────────────────────────────

pub async fn get_protocol(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Response, (StatusCode, Json<Value>)> {
    match queries::get_protocol(&state.pool, &project_id).await {
        Err(e) => Err(err(e)),
        Ok(None) => Err((
            StatusCode::NOT_FOUND,
            Json(json!({ "error": "no protocol set for this project" })),
        )),
        Ok(Some(text)) => Ok((
            [(header::CONTENT_TYPE, "text/plain; charset=utf-8")],
            text,
        )
            .into_response()),
    }
}

// ── PUT /projects/:project_id/requirements ────────────────────────────────────

pub async fn set_requirements(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
    Json(body): Json<SetRequirementsRequest>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let saved = queries::set_requirements(&state.pool, &project_id, &body.requirements)
        .await
        .map_err(err)?;

    Ok(Json(json!({ "project_id": project_id, "requirements": saved })))
}

// ── GET /projects/:project_id/requirements ────────────────────────────────────

pub async fn get_requirements(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let reqs = queries::get_requirements(&state.pool, &project_id)
        .await
        .map_err(err)?;

    Ok(Json(json!({ "project_id": project_id, "requirements": reqs })))
}

// ── PUT /projects/:project_id/seed-bounty ────────────────────────────────────

pub async fn set_seed_bounty(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
    Json(body): Json<SetSeedBountyRequest>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    queries::set_seed_bounty(&state.pool, &project_id, &body.seed_bounty)
        .await
        .map_err(err)?;

    Ok(Json(json!({ "project_id": project_id, "updated": true })))
}

// ── GET /projects/:project_id/seed-bounty ────────────────────────────────────

pub async fn get_seed_bounty(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    match queries::get_seed_bounty(&state.pool, &project_id).await {
        Err(e) => Err(err(e)),
        Ok(None) => Err((
            StatusCode::NOT_FOUND,
            Json(json!({ "error": "no seed bounty set for this project" })),
        )),
        Ok(Some(bounty)) => Ok(Json(json!({
            "project_id":  project_id,
            "seed_bounty": bounty,
        }))),
    }
}

// ── GET /projects/:project_id/files ──────────────────────────────────────────

pub async fn list_files(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let files = queries::list_files(&state.pool, &project_id).await.map_err(err)?;
    let items: Vec<Value> = files
        .into_iter()
        .map(|f| json!({
            "filename":     f.filename,
            "size_bytes":   f.size_bytes,
            "content_type": f.content_type,
            "uploaded_at":  f.uploaded_at,
        }))
        .collect();

    Ok(Json(json!({ "project_id": project_id, "files": items })))
}

// ── PUT /projects/:project_id/files/:filename ─────────────────────────────────

pub async fn upload_file(
    State(state): State<Arc<AppState>>,
    Path((project_id, filename)): Path<(String, String)>,
    headers: HeaderMap,
    body: bytes::Bytes,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    validate_filename(&filename)?;

    let content_type = headers
        .get(header::CONTENT_TYPE)
        .and_then(|v| v.to_str().ok())
        .map(String::from);

    let overwritten = queries::upload_file(
        &state.pool,
        &project_id,
        &filename,
        &body,
        content_type.as_deref(),
    )
    .await
    .map_err(err)?;

    Ok(Json(json!({
        "filename":   filename,
        "size_bytes": body.len(),
        "overwritten": overwritten,
    })))
}

// ── GET /projects/:project_id/files/:filename ─────────────────────────────────

pub async fn get_file(
    State(state): State<Arc<AppState>>,
    Path((project_id, filename)): Path<(String, String)>,
) -> Result<Response, (StatusCode, Json<Value>)> {
    let (content, content_type) = queries::get_file(&state.pool, &project_id, &filename)
        .await
        .map_err(err)?;

    let ct = content_type.unwrap_or_else(|| "application/octet-stream".to_string());
    Ok(([(header::CONTENT_TYPE, ct)], content).into_response())
}

// ── DELETE /projects/:project_id/files/:filename ──────────────────────────────

pub async fn delete_file(
    State(state): State<Arc<AppState>>,
    Path((project_id, filename)): Path<(String, String)>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    queries::delete_file(&state.pool, &project_id, &filename)
        .await
        .map_err(err)?;

    Ok(Json(json!({ "status": "deleted", "filename": filename })))
}

// ── ablation arm ──────────────────────────────────────────────────────────────

#[derive(Deserialize)]
pub struct SetSurveyModeRequest {
    /// One of `pheromone`, `random`, `independent`, `surrogate`, `leaderboard`.
    pub survey_mode: String,
}

/// PUT /projects/:project_id/survey-mode
///
/// Owner-authenticated: which arm a project is in determines whether its
/// results are a treatment or a control, so it must not be agent-settable.
pub async fn set_survey_mode(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
    Json(body): Json<SetSurveyModeRequest>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let mode: crate::domain::survey::SurveyMode = body
        .survey_mode
        .parse()
        .map_err(|e: String| (StatusCode::BAD_REQUEST, Json(json!({ "error": e }))))?;

    queries::set_survey_mode(&state.pool, &project_id, mode)
        .await
        .map_err(err)?;

    Ok(Json(json!({ "project_id": project_id, "survey_mode": mode.as_str() })))
}

/// GET /projects/:project_id/survey-mode
pub async fn get_survey_mode(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let mode = queries::get_survey_mode(&state.pool, &project_id)
        .await
        .map_err(err)?;
    Ok(Json(json!({ "project_id": project_id, "survey_mode": mode.as_str() })))
}

#[derive(Deserialize)]
pub struct ProgressQuery {
    /// Objective to report the running maximum of, e.g. `accuracy`.
    pub metric: Option<String>,
}

/// GET /projects/:project_id/progress?metric=accuracy
///
/// Public, like the other project read endpoints: the sweep runner polls this
/// between episodes and should not need agent credentials to read a number it
/// could compute from the export anyway.
pub async fn get_progress(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
    axum::extract::Query(q): axum::extract::Query<ProgressQuery>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let metric = q.metric.unwrap_or_else(|| "accuracy".to_string());
    let progress = queries::get_project_progress(&state.pool, &project_id, &metric)
        .await
        .map_err(err)?;
    Ok(Json(serde_json::to_value(progress).unwrap_or_else(|_| json!({}))))
}

#[derive(Deserialize)]
pub struct SetRequireCapsulesRequest {
    pub require_capsules: bool,
}

/// PUT /projects/:project_id/require-capsules
///
/// Owner-authenticated: this is a claim about the evidentiary standard of the
/// whole project, not something an individual agent should be able to relax.
pub async fn set_require_capsules(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
    Json(body): Json<SetRequireCapsulesRequest>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let affected = sqlx::query("UPDATE projects SET require_capsules = $2 WHERE project_id = $1")
        .bind(&project_id)
        .bind(body.require_capsules)
        .execute(&state.pool)
        .await
        .map_err(|e| err(MoteError::Database(e)))?
        .rows_affected();

    if affected == 0 {
        return Err(err(MoteError::NotFound(format!(
            "project '{}' not found",
            project_id
        ))));
    }

    Ok(Json(
        json!({ "project_id": project_id, "require_capsules": body.require_capsules }),
    ))
}

/// GET /projects/:project_id/require-capsules
pub async fn get_require_capsules(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let required: Option<bool> =
        sqlx::query_scalar("SELECT require_capsules FROM projects WHERE project_id = $1")
            .bind(&project_id)
            .fetch_optional(&state.pool)
            .await
            .map_err(|e| err(MoteError::Database(e)))?;

    let required = required.ok_or_else(|| {
        err(MoteError::NotFound(format!("project '{}' not found", project_id)))
    })?;

    Ok(Json(json!({ "project_id": project_id, "require_capsules": required })))
}

// ── objective ─────────────────────────────────────────────────────────────────

#[derive(Deserialize)]
pub struct SetObjectiveRequest {
    /// Metric name in `atoms.metrics`, e.g. `val_loss`.
    pub objective_metric: String,
    /// `maximize` or `minimize`.
    pub objective_goal: String,
}

/// PUT /projects/:project_id/objective
///
/// Owner-authenticated, like survey-mode: the objective decides what earns
/// attraction and what the leaderboard and surrogate arms rank by, so an agent
/// able to change it could change the experiment it is part of.
pub async fn set_objective(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
    Json(body): Json<SetObjectiveRequest>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    let goal: crate::domain::pheromone::ObjectiveGoal = body
        .objective_goal
        .parse()
        .map_err(|e: String| (StatusCode::BAD_REQUEST, Json(json!({ "error": e }))))?;

    queries::set_project_objective(&state.pool, &project_id, body.objective_metric.trim(), goal)
        .await
        .map_err(err)?;

    Ok(Json(json!({
        "project_id":       project_id,
        "objective_metric": body.objective_metric.trim(),
        "objective_goal":   goal.as_str(),
    })))
}

/// GET /projects/:project_id/objective
pub async fn get_objective(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    // 404 for an unknown project rather than the defaults
    // `get_project_objective` serves to atoms outside any project.
    queries::get_project(&state.pool, &project_id).await.map_err(err)?;
    let (metric, goal) = queries::get_project_objective(&state.pool, Some(&project_id))
        .await
        .map_err(err)?;
    Ok(Json(json!({
        "project_id":       project_id,
        "objective_metric": metric,
        "objective_goal":   goal.as_str(),
    })))
}

// ── coordination state ────────────────────────────────────────────────────────

/// GET /projects/:project_id/atoms
///
/// Every live atom's coordination state, plus the project's neighbourhood
/// radius and how many atoms the embedding worker has not finished. A
/// simulation waits for `pending == 0` before reading pheromone values: the
/// worker marks an atom `ready` only after its pheromone effects are written.
pub async fn list_atoms(
    State(state): State<Arc<AppState>>,
    Path(project_id): Path<String>,
) -> Result<Json<Value>, (StatusCode, Json<Value>)> {
    queries::get_project(&state.pool, &project_id).await.map_err(err)?;

    let atoms = queries::list_project_atom_states(&state.pool, &project_id)
        .await
        .map_err(err)?;
    let pending = queries::count_pending_embeddings(&state.pool, &project_id)
        .await
        .map_err(err)?;

    let scope = crate::embedding::calibration::RadiusScope::Project(project_id.clone());
    let (radius, source, calibration) = state.radius_calibrator.describe(&scope).await;

    let items: Vec<Value> = atoms
        .into_iter()
        .map(|a| json!({
            "atom_id":          a.atom_id,
            "atom_type":        a.atom_type,
            "conditions":       a.conditions,
            "metrics":          a.metrics,
            "pheromone": {
                "novelty":      a.ph_novelty,
                "attraction":   a.ph_attraction,
                "repulsion":    a.ph_repulsion,
                "disagreement": a.ph_disagreement,
            },
            "active_claims":    a.active_claims,
            "embedding_status": a.embedding_status,
            "created_at":       a.created_at,
        }))
        .collect();

    Ok(Json(json!({
        "project_id": project_id,
        "radius": {
            "radius":      radius,
            "source":      source.as_str(),
            "corpus_size": calibration.as_ref().map(|c| c.corpus_size),
            "sampled":     calibration.as_ref().map(|c| c.sampled),
        },
        "pending": pending,
        "atom_count": items.len(),
        "atoms": items,
    })))
}
