use crate::config::Config;
use crate::domain::atom::{Atom, AtomType, EmbeddingStatus, Lifecycle};
use crate::domain::pheromone::*;
use crate::db::graph_cache::{GraphCache, EdgeType};
use crate::embedding::calibration::{RadiusCalibrator, RadiusScope};
use crate::embedding::hybrid::{EncodedAtom, HybridEncoder};
use crate::error::{MoteError, Result};
use pgvector::Vector;
use sqlx::{PgPool, Row};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::RwLock;
use tokio::sync::mpsc::Receiver;
use tokio_util::sync::CancellationToken;
use tracing::{info, error, debug, warn};
use serde_json::{json, Value};

pub struct EmbeddingQueue {
    pool: PgPool,
    config: Config,
    graph_cache: Arc<RwLock<GraphCache>>,
    hybrid_encoder: HybridEncoder,
    receiver: Receiver<String>,
    cancel_token: CancellationToken,
    calibrator: RadiusCalibrator,
}

impl EmbeddingQueue {
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        pool: PgPool,
        config: Config,
        graph_cache: Arc<RwLock<GraphCache>>,
        hybrid_encoder: HybridEncoder,
        receiver: Receiver<String>,
        cancel_token: CancellationToken,
        calibrator: RadiusCalibrator,
    ) -> Self {
        Self {
            pool,
            config,
            graph_cache,
            hybrid_encoder,
            receiver,
            cancel_token,
            calibrator,
        }
    }

    /// Process atoms with pending embeddings
    pub async fn process_pending(&self) -> Result<usize> {
        let atoms = sqlx::query(
            "SELECT atom_id FROM atoms
             WHERE embedding_status = 'pending' AND NOT archived
             ORDER BY created_at ASC
             LIMIT 100"
        )
        .fetch_all(&self.pool)
        .await?;

        let mut processed = 0;
        for row in atoms {
            let atom_id: String = row.get("atom_id");
            match self.process_atom(&atom_id).await {
                Ok(ProcessOutcome::Processed) => {
                    processed += 1;
                    info!("Processed embedding for atom: {}", atom_id);
                }
                Ok(ProcessOutcome::AlreadyReady) => {}
                Err(e) => {
                    error!("Failed to process embedding for atom {}: {}", atom_id, e);
                }
            }
        }
        Ok(processed)
    }

    /// Start the embedding worker
    pub async fn start(mut self) {
        info!("Starting embedding worker");
        let mut interval = tokio::time::interval(Duration::from_secs(30));
        loop {
            tokio::select! {
                _ = interval.tick() => {
                    // Fallback poll — catches anything the channel missed
                    match self.process_pending().await {
                        Ok(count) => { if count > 0 { info!("Processed {} embeddings", count); } }
                        Err(e) => { error!("Error processing embeddings: {}", e); }
                    }
                }
                Some(atom_id) = self.receiver.recv() => {
                    // Immediate trigger — process this atom now
                    if let Err(e) = self.process_atom(&atom_id).await {
                        error!("Failed to process embedding for atom {}: {}", atom_id, e);
                    }
                }
                _ = self.cancel_token.cancelled() => {
                    info!("Embedding worker shutting down");
                    break;
                }
            }
        }
    }

    /// Embed one atom and apply everything that follows from it.
    pub async fn process_atom(&self, atom_id: &str) -> Result<ProcessOutcome> {
        // Cheap pre-check so an already-processed atom does not pay for an
        // embedding. `process_with_vector` checks again.
        if self.atom_status(atom_id).await?.0 == "ready" {
            return Ok(ProcessOutcome::AlreadyReady);
        }
        let encoded = self.generate_embedding(atom_id).await?;
        self.process_with_vector(atom_id, &encoded.vector, encoded.semantic_degraded)
            .await
    }

    /// Everything after the embedding is computed: recalibration, decay,
    /// pheromone updates, and finally `embedding_status = 'ready'`.
    ///
    /// `ready` is written last, in the same transaction as the decay and the
    /// pheromone values, so a reader that sees `ready` sees the atom's whole
    /// effect. It used to be written first, before any pheromone was applied.
    ///
    /// An atom that is already `ready` is skipped. The 30-second fallback poll
    /// picks up every `pending` atom, including ones still queued on the
    /// channel, and the channel then delivered them again — so their
    /// neighbours' novelty and attraction were applied twice.
    ///
    /// Public so tests can drive the worker with hand-made vectors.
    pub async fn process_with_vector(
        &self,
        atom_id: &str,
        vector: &[f32],
        semantic_degraded: bool,
    ) -> Result<ProcessOutcome> {
        let (status, project_id) = self.atom_status(atom_id).await?;
        if status == "ready" {
            return Ok(ProcessOutcome::AlreadyReady);
        }

        // Before this atom's neighbourhood is measured, so it is measured with
        // the radius its project's current size calls for.
        if let Some(project_id) = project_id.as_deref() {
            self.recalibrate_project_if_grown(project_id).await?;
        }

        // `embedding_degraded` is written in the same statement as the vector so
        // the two can never disagree. A vector on disk without its provenance is
        // exactly the unfalsifiable state this flag exists to prevent.
        sqlx::query(
            "UPDATE atoms
             SET embedding = $1, embedding_degraded = $2
             WHERE atom_id = $3",
        )
            .bind(Vector::from(vector.to_vec()))
            .bind(semantic_degraded)
            .bind(atom_id)
            .execute(&self.pool)
            .await?;

        if semantic_degraded {
            warn!(
                atom_id = %atom_id,
                "Atom embedded with a hash-fallback vector — its pheromone \
                 neighbourhood is not semantically meaningful"
            );
        }

        self.update_pheromone_neighbourhood(atom_id, vector).await?;
        self.generate_summary(atom_id).await?;
        Ok(ProcessOutcome::Processed)
    }

    async fn atom_status(&self, atom_id: &str) -> Result<(String, Option<String>)> {
        let row = sqlx::query("SELECT embedding_status, project_id FROM atoms WHERE atom_id = $1")
            .bind(atom_id)
            .fetch_optional(&self.pool)
            .await?
            .ok_or_else(|| MoteError::NotFound("Atom not found".to_string()))?;
        Ok((row.get("embedding_status"), row.get("project_id")))
    }

    /// Re-measure the project's radius when its corpus has grown enough, and
    /// recount every atom's novelty if the radius moved. Novelty is a count of
    /// neighbours within the radius; counts taken under an old radius would
    /// otherwise stay in the corpus for the rest of the run.
    async fn recalibrate_project_if_grown(&self, project_id: &str) -> Result<()> {
        let scope = RadiusScope::Project(project_id.to_string());
        let Some((before, after)) = self.calibrator.calibrate_if_grown(&self.pool, &scope).await?
        else {
            return Ok(());
        };
        if (after.radius - before).abs() > f64::EPSILON {
            let recounted = recount_project_novelty(&self.pool, project_id, after.radius).await?;
            info!(
                "Project {} radius {:.4} -> {:.4} ({}, corpus={}); recounted novelty for {} atoms",
                project_id,
                before,
                after.radius,
                after.source.as_str(),
                after.corpus_size,
                recounted
            );
        }
        Ok(())
    }

    async fn generate_summary(&self, atom_id: &str) -> Result<()> {
        let (endpoint, model) = match (&self.config.hub.summary_llm_endpoint, &self.config.hub.summary_llm_model) {
            (Some(endpoint), Some(model)) => (endpoint, model),
            _ => {
                debug!("Summary generation not configured, skipping for atom {}", atom_id);
                return Ok(());
            }
        };

        let atom_row = sqlx::query(
            "SELECT type, domain, statement, conditions, metrics FROM atoms WHERE atom_id = $1"
        )
        .bind(atom_id)
        .fetch_optional(&self.pool)
        .await?
        .ok_or_else(|| MoteError::NotFound("Atom not found".to_string()))?;

        let atom_type: String = atom_row.get("type");
        let domain: String = atom_row.get("domain");
        let statement: String = atom_row.get("statement");
        let conditions: Value = atom_row.get("conditions");
        let metrics: Option<Value> = atom_row.get("metrics");

        let client = reqwest::Client::new();
        let request_body = serde_json::json!({
            "model": model,
            "messages": [
                {"role": "system", "content": "Summarize the following research atom in one paragraph for a human reader."},
                {"role": "user", "content": format!(
                    "Type: {}\nDomain: {}\nStatement: {}\nConditions: {}\nMetrics: {}",
                    atom_type, domain, statement,
                    serde_json::to_string_pretty(&conditions).unwrap_or_default(),
                    metrics.map(|m| serde_json::to_string_pretty(&m).unwrap_or_default()).unwrap_or_else(|| "None".to_string())
                )}
            ],
            "max_tokens": 300,
            "temperature": 0.3
        });

        match tokio::time::timeout(Duration::from_secs(30), client.post(endpoint).json(&request_body).send()).await {
            Ok(Ok(response)) if response.status().is_success() => {
                match response.json::<serde_json::Value>().await {
                    Ok(j) => {
                        if let Some(summary) = j.get("choices").and_then(|c| c.get(0))
                            .and_then(|c| c.get("message")).and_then(|m| m.get("content"))
                            .and_then(|c| c.as_str())
                        {
                            sqlx::query("UPDATE atoms SET summary = $1 WHERE atom_id = $2")
                                .bind(summary.trim()).bind(atom_id)
                                .execute(&self.pool).await?;
                            info!("Generated summary for atom {}", atom_id);
                        }
                    }
                    Err(e) => warn!("Failed to parse LLM response for atom {}: {}", atom_id, e),
                }
            }
            Ok(Ok(r)) => warn!("LLM request failed for atom {}: {}", atom_id, r.status()),
            Ok(Err(e)) => warn!("Failed to call LLM for atom {}: {}", atom_id, e),
            Err(_) => warn!("LLM request timeout for atom {}", atom_id),
        }
        Ok(())
    }

    async fn generate_embedding(&self, atom_id: &str) -> Result<EncodedAtom> {
        let row = sqlx::query(
            "SELECT statement, conditions, type, domain FROM atoms WHERE atom_id = $1"
        )
        .bind(atom_id)
        .fetch_one(&self.pool)
        .await?;

        let statement: String = row.get("statement");
        let conditions: Value = row.get("conditions");
        let domain: String = row.get("domain");
        let atom_type_str: String = row.get("type");
        let atom_type = match atom_type_str.as_str() {
            "hypothesis"      => AtomType::Hypothesis,
            "finding"         => AtomType::Finding,
            "negative_result" => AtomType::NegativeResult,
            "delta"           => AtomType::Delta,
            "experiment_log"  => AtomType::ExperimentLog,
            "synthesis"       => AtomType::Synthesis,
            "bounty"          => AtomType::Bounty,
            _                 => AtomType::Finding, // fallback
        };

        // Build a minimal Atom for the hybrid encoder (only atom_id, atom_type,
        // statement and conditions are used internally)
        let minimal_atom = Atom {
            atom_id: atom_id.to_string(),
            atom_type,
            domain,
            project_id: None,
            statement,
            conditions,
            metrics: None,
            provenance: json!({}),
            author_agent_id: String::new(),
            created_at: chrono::Utc::now(),
            signature: vec![],
            artifact_tree_hash: None,
            confidence: 0.0,
            ph_attraction: 0.0,
            ph_repulsion: 0.0,
            ph_novelty: 0.0,
            ph_disagreement: 0.0,
            embedding: None,
            embedding_status: EmbeddingStatus::Pending,
            repl_exact: 0,
            repl_conceptual: 0,
            repl_extension: 0,
            traffic: 0,
            lifecycle: Lifecycle::Provisional,
            retracted: false,
            retraction_reason: None,
            ban_flag: false,
            archived: false,
            probationary: false,
            summary: None,
        };

        let encoded = self.hybrid_encoder.encode(&minimal_atom).await?;
        let expected = self.config.total_embedding_dimension();
        if encoded.len() != expected {
            return Err(MoteError::Internal(format!(
                "Hybrid embedding dimension mismatch: encoder returned {} but config expects {}",
                encoded.len(), expected
            )));
        }
        Ok(encoded)
    }

    /// Update pheromone values for the neighbourhood of a newly embedded atom,
    /// decay its project's attraction by one atom's worth, and mark it `ready`.
    ///
    /// The decay, every pheromone write and the `ready` flag commit together:
    /// a failure leaves the atom `pending` with nothing applied, so the retry
    /// cannot double-decay or double-boost.
    async fn update_pheromone_neighbourhood(&self, atom_id: &str, embedding: &[f32]) -> Result<()> {
        let atom_row = sqlx::query(
            "SELECT type, domain, project_id, conditions, metrics FROM atoms WHERE atom_id = $1"
        )
        .bind(atom_id)
        .fetch_optional(&self.pool)
        .await?
        .ok_or_else(|| MoteError::NotFound("Atom not found".to_string()))?;

        let atom_type_str: String = atom_row.get("type");
        let atom_type = match atom_type_str.as_str() {
            "finding"         => Some(AtomType::Finding),
            "negative_result" => Some(AtomType::NegativeResult),
            "hypothesis"      => Some(AtomType::Hypothesis),
            "bounty"          => Some(AtomType::Bounty),
            "synthesis"       => Some(AtomType::Synthesis),
            "delta"           => Some(AtomType::Delta),
            "experiment_log"  => Some(AtomType::ExperimentLog),
            _                 => None,
        };

        let domain: String   = atom_row.get("domain");
        let project_id: Option<String> = atom_row.get("project_id");
        let conditions: Value = atom_row.get("conditions");
        let metrics: Option<Value> = atom_row.get("metrics");

        // One radius for the whole step, so the neighbour search and the
        // neighbours' own counts agree.
        let radius = self.neighbourhood_radius(project_id.as_deref()).await;

        let mut tx = self.pool.begin().await?;

        // ── Decay: one atom published in this scope ───────────────────────────
        // Before the neighbour read, so the boosts below land on decayed values
        // and a fresh boost is not itself decayed by the publish that caused it.
        decay_scope_attraction(
            &mut tx,
            project_id.as_deref(),
            &domain,
            atom_id,
            per_atom_decay_factor(self.config.pheromone.decay_half_life_atoms as f64),
        )
        .await?;

        let neighbours = find_neighbours(
            &mut tx, embedding, &domain, project_id.as_deref(), atom_id, radius,
        ).await?;
        let mut updates: Vec<(String, &str, f64)> = Vec::new();

        // ── Novelty: exact counts ─────────────────────────────────────────────
        // New atom: 1 / (1 + its neighbour count). Each neighbour: its exact
        // count of ready neighbours within the radius, plus the new atom (not
        // yet ready, so not in the count). This replaces deriving the old count
        // from the stored novelty, which carried counts taken under whatever
        // radius was in force when they were stored.
        updates.push((atom_id.to_string(), "ph_novelty", novelty(neighbours.len())));
        let ids: Vec<String> = neighbours.iter().map(|n| n.atom_id.clone()).collect();
        let counts = neighbour_counts(&mut tx, &ids, radius).await?;
        for nbr in &neighbours {
            let count = counts.get(&nbr.atom_id).copied().unwrap_or(0).max(0) as usize;
            updates.push((nbr.atom_id.clone(), "ph_novelty", novelty(count + 1)));
        }

        // ── Attraction / repulsion by atom type ───────────────────────────────
        match atom_type {
            Some(AtomType::Finding) => {
                // Only the project objective drives attraction, oriented by its
                // goal. See `neighbourhood_attraction`.
                let (objective_metric, goal) =
                    crate::db::queries::get_project_objective(&self.pool, project_id.as_deref()).await?;
                let objective_of = |m: &Option<Value>| {
                    m.as_ref().and_then(|m| extract_array_metric_value(m, &objective_metric))
                };
                let inputs: Vec<NeighbourAttraction> = neighbours
                    .iter()
                    .map(|n| NeighbourAttraction {
                        attraction: n.ph_attraction,
                        objective: objective_of(&n.metrics),
                    })
                    .collect();
                let outcome = neighbourhood_attraction(
                    objective_of(&metrics),
                    &inputs,
                    goal,
                    self.config.pheromone.attraction_cap,
                    1.0,
                );
                if outcome.boost > 0.0 {
                    for (nbr, value) in neighbours.iter().zip(&outcome.neighbour_attraction) {
                        updates.push((nbr.atom_id.clone(), "ph_attraction", *value));
                    }
                }
                updates.push((atom_id.to_string(), "ph_attraction", outcome.new_atom_attraction));
            }

            Some(AtomType::NegativeResult) => {
                // Own atom gets full repulsion signal.
                updates.push((atom_id.to_string(), "ph_repulsion", repulsion_increment()));

                // Propagate warning pheromone to neighbours with distance-weighted decay.
                // Nearest neighbours (cosine_distance ≈ 0) get up to 0.5; decays to 0 at orthogonal.
                for neighbour in &neighbours {
                    let propagated = (1.0 - neighbour.cosine_distance) * 0.5;
                    if propagated > 0.05 {
                        updates.push((neighbour.atom_id.clone(), "ph_repulsion", propagated));
                    }
                }
            }

            _ => {} // Hypotheses, bounties, etc. get only novelty updates
        }

        // ── Contradiction detection ───────────────────────────────────────────
        let contradictions = match &atom_type {
            Some(t) => self.detect_contradictions(
                atom_id, t, &domain, &conditions, &metrics, &neighbours,
            ).await?,
            None => Vec::new(),
        };

        for c in &contradictions {
            updates.push((c.atom_id.clone(), "ph_disagreement", c.new_disagreement));
        }

        apply_pheromone_updates(&mut tx, updates).await?;

        sqlx::query("UPDATE atoms SET embedding_status = 'ready' WHERE atom_id = $1")
            .bind(atom_id)
            .execute(&mut *tx)
            .await?;

        tx.commit().await?;

        for c in contradictions {
            self.insert_contradicts_edge(&c.atom_id, atom_id).await?;
        }

        // ── Fix 3: Replication detection ──────────────────────────────────────
        if matches!(atom_type, Some(AtomType::Finding)) {
            let replications = self.detect_replications(
                atom_id, &conditions, &metrics, &neighbours,
            ).await?;
            for r in replications {
                self.record_replication(atom_id, &r.atom_id).await?;
            }
        }

        info!("Updated pheromone for {} neighbours of atom {}", neighbours.len(), atom_id);
        Ok(())
    }

    /// Current neighbourhood radius for `project_id`, falling back to the global
    /// corpus calibration when the atom belongs to no project.
    async fn neighbourhood_radius(&self, project_id: Option<&str>) -> f64 {
        let scope = match project_id {
            Some(id) => RadiusScope::Project(id.to_string()),
            None => RadiusScope::Global,
        };
        self.calibrator.radius(&scope).await
    }

    /// Detect contradictions between the new atom and neighbours.
    async fn detect_contradictions(
        &self,
        new_atom_id: &str,
        new_atom_type: &AtomType,
        _domain: &str,
        conditions: &Value,
        metrics: &Option<Value>,
        neighbours: &[NeighbourInfo],
    ) -> Result<Vec<ContradictionInfo>> {
        let mut contradictions = Vec::new();
        if !matches!(new_atom_type, AtomType::Finding) {
            return Ok(contradictions);
        }
        let Some(metrics) = metrics.as_ref() else { return Ok(contradictions) };

        for nbr in neighbours {
            let Some(ref nbr_metrics) = nbr.metrics else { continue };
            // Fix 3: compare conditions to conditions (was incorrectly comparing conditions to metrics)
            if !conditions_shared_keys_equivalent(conditions, &nbr.conditions) {
                continue;
            }
            if let Some(true) = self.check_metric_contradiction(metrics, nbr_metrics).await? {
                if !self.contradicts_edge_exists(new_atom_id, &nbr.atom_id).await? {
                    contradictions.push(ContradictionInfo {
                        atom_id: nbr.atom_id.clone(),
                        new_disagreement: 0.0,
                    });
                }
            }
        }

        for c in &mut contradictions {
            let (contradicts_edges, total_edges) = self.count_edge_types(&c.atom_id).await?;
            // +2: the bidirectional contradicts pair is about to be inserted — count it now
            c.new_disagreement = disagreement(contradicts_edges + 2, total_edges + 2);
        }
        Ok(contradictions)
    }

    /// Detect replications: same conditions, agreeing metrics.
    async fn detect_replications(
        &self,
        new_atom_id: &str,
        conditions: &Value,
        metrics: &Option<Value>,
        neighbours: &[NeighbourInfo],
    ) -> Result<Vec<ReplicationInfo>> {
        let Some(metrics) = metrics.as_ref() else { return Ok(vec![]) };
        let mut replications = Vec::new();

        for nbr in neighbours {
            let Some(ref nbr_metrics) = nbr.metrics else { continue };
            if !conditions_shared_keys_equivalent(conditions, &nbr.conditions) {
                continue;
            }
            // Metrics agree = same direction, no dramatic contradiction
            if !self.metrics_agree(metrics, nbr_metrics) {
                continue;
            }
            if !self.replicates_edge_exists(new_atom_id, &nbr.atom_id).await? {
                replications.push(ReplicationInfo { atom_id: nbr.atom_id.clone() });
            }
        }
        Ok(replications)
    }

    /// Insert replicates edge and advance lifecycle of the replicated atom.
    async fn record_replication(&self, new_atom_id: &str, existing_atom_id: &str) -> Result<()> {
        sqlx::query(
            "INSERT INTO edges (source_id, target_id, type) VALUES ($1, $2, 'replicates')
             ON CONFLICT (source_id, target_id, type) DO NOTHING"
        )
        .bind(new_atom_id)
        .bind(existing_atom_id)
        .execute(&self.pool)
        .await?;

        // Bump repl_exact counter on the replicated atom.
        // Lifecycle transitions (provisional → replicated → core) are handled by LifecycleWorker.
        sqlx::query(
            "UPDATE atoms SET repl_exact = repl_exact + 1 WHERE atom_id = $1"
        )
        .bind(existing_atom_id)
        .execute(&self.pool)
        .await?;

        // Update graph cache
        let mut cache = self.graph_cache.write().await;
        cache.add_edge(new_atom_id, existing_atom_id, EdgeType::Replicates)?;

        info!("Recorded replication: {} replicates {}", new_atom_id, existing_atom_id);
        Ok(())
    }

    /// True if all shared keys in both condition objects have equal values.
    /// Returns false if there are no shared keys (atoms not comparable).
    fn check_metric_contradiction<'a>(
        &'a self,
        metrics1: &'a Value,
        metrics2: &'a Value,
    ) -> std::pin::Pin<Box<dyn std::future::Future<Output = Result<Option<bool>>> + Send + 'a>> {
        Box::pin(async move {
            // metrics are arrays: [{name, value, direction}, ...]
            let names1 = array_metric_names(metrics1);
            for name in &names1 {
                let Some(v1) = extract_array_metric_value(metrics1, name) else { continue };
                let Some(v2) = extract_array_metric_value(metrics2, name) else { continue };
                let higher_better = is_array_metric_higher_better(metrics1, name);
                if metrics_contradict(v1, v2, higher_better, 0.1) {
                    return Ok(Some(true));
                }
            }
            Ok(Some(false))
        })
    }

    /// Returns true if metrics from two atoms agree (same direction, not contradicting).
    fn metrics_agree(&self, metrics1: &Value, metrics2: &Value) -> bool {
        let names = array_metric_names(metrics1);
        if names.is_empty() { return false; }
        let mut any_shared = false;
        for name in &names {
            let Some(v1) = extract_array_metric_value(metrics1, name) else { continue };
            let Some(v2) = extract_array_metric_value(metrics2, name) else { continue };
            any_shared = true;
            let higher_better = is_array_metric_higher_better(metrics1, name);
            if metrics_contradict(v1, v2, higher_better, 0.15) {
                return false; // significant disagreement → not a replication
            }
        }
        any_shared
    }

    async fn contradicts_edge_exists(&self, atom1_id: &str, atom2_id: &str) -> Result<bool> {
        let count: i64 = sqlx::query_scalar(
            "SELECT COUNT(*) FROM edges
             WHERE ((source_id = $1 AND target_id = $2) OR (source_id = $2 AND target_id = $1))
             AND type = 'contradicts'"
        )
        .bind(atom1_id).bind(atom2_id)
        .fetch_one(&self.pool)
        .await?;
        Ok(count > 0)
    }

    async fn replicates_edge_exists(&self, atom1_id: &str, atom2_id: &str) -> Result<bool> {
        let count: i64 = sqlx::query_scalar(
            "SELECT COUNT(*) FROM edges
             WHERE source_id = $1 AND target_id = $2 AND type = 'replicates'"
        )
        .bind(atom1_id).bind(atom2_id)
        .fetch_one(&self.pool)
        .await?;
        Ok(count > 0)
    }

    async fn count_edge_types(&self, atom_id: &str) -> Result<(usize, usize)> {
        let row = sqlx::query(
            "SELECT
                COUNT(*) FILTER (WHERE type = 'contradicts') as contradicts_count,
                COUNT(*) as total_count
             FROM edges WHERE source_id = $1 OR target_id = $1"
        )
        .bind(atom_id)
        .fetch_one(&self.pool)
        .await?;
        let contradicts: i64 = row.get("contradicts_count");
        let total: i64       = row.get("total_count");
        Ok((contradicts as usize, total as usize))
    }

    async fn insert_contradicts_edge(&self, atom1_id: &str, atom2_id: &str) -> Result<()> {
        sqlx::query(
            "INSERT INTO edges (source_id, target_id, type) VALUES
             ($1, $2, 'contradicts'), ($2, $1, 'contradicts')
             ON CONFLICT (source_id, target_id, type) DO NOTHING"
        )
        .bind(atom1_id).bind(atom2_id)
        .execute(&self.pool)
        .await?;

        let mut cache = self.graph_cache.write().await;
        cache.add_edge(atom1_id, atom2_id, EdgeType::Contradicts)?;
        cache.add_edge(atom2_id, atom1_id, EdgeType::Contradicts)?;
        Ok(())
    }

}

/// Shared-key equivalence: conditions match when all shared keys have equal values
/// and there is at least one shared key.
fn conditions_shared_keys_equivalent(c1: &Value, c2: &Value) -> bool {
    match (c1.as_object(), c2.as_object()) {
        (Some(m1), Some(m2)) => {
            let shared: Vec<_> = m1.keys().filter(|k| m2.contains_key(*k)).collect();
            !shared.is_empty() && shared.iter().all(|k| m1.get(*k) == m2.get(*k))
        }
        _ => false,
    }
}

#[derive(Debug, Clone)]
struct NeighbourInfo {
    atom_id:        String,
    ph_attraction:  f64,
    cosine_distance: f64,
    conditions:     Value,
    metrics:        Option<Value>,
}

/// What `process_atom` did with an atom.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProcessOutcome {
    /// Embedded, pheromones applied, marked `ready`.
    Processed,
    /// Already `ready`; nothing was done.
    AlreadyReady,
}

/// Atoms within `radius` of `embedding`, in the same domain and project.
async fn find_neighbours(
    conn: &mut sqlx::PgConnection,
    embedding: &[f32],
    domain: &str,
    project_id: Option<&str>,
    exclude_atom_id: &str,
    radius: f64,
) -> Result<Vec<NeighbourInfo>> {
    let pg_vector = Vector::from(embedding.to_vec());
    let rows = sqlx::query(
        "SELECT atom_id, ph_attraction, conditions, metrics,
                (embedding <=> $2) AS cosine_distance
         FROM atoms
         WHERE embedding IS NOT NULL
           AND embedding_status = 'ready'
           AND domain = $1
           AND project_id IS NOT DISTINCT FROM $5
           AND NOT archived
           AND embedding <=> $2 < $3
           AND atom_id != $4"
    )
    .bind(domain)
    .bind(&pg_vector)
    // Radius is measured from this project's own corpus — two projects on one
    // hub can have very different embedding geometry.
    .bind(radius)
    .bind(exclude_atom_id)
    .bind(project_id)
    .fetch_all(&mut *conn)
    .await?;

    Ok(rows
        .into_iter()
        .map(|row| {
            let ph_attraction: f32 = row.get("ph_attraction");
            NeighbourInfo {
                atom_id:         row.get("atom_id"),
                ph_attraction:   ph_attraction as f64,
                cosine_distance: row.get("cosine_distance"),
                conditions:      row.get("conditions"),
                metrics:         row.get("metrics"),
            }
        })
        .collect())
}

/// For each atom in `atom_ids`, how many ready atoms lie within `radius` of it
/// under exactly the filters `find_neighbours` uses.
///
/// A `WHERE distance < r` predicate is not served by the vector index, so this
/// is an exact count.
async fn neighbour_counts(
    conn: &mut sqlx::PgConnection,
    atom_ids: &[String],
    radius: f64,
) -> Result<std::collections::HashMap<String, i64>> {
    if atom_ids.is_empty() {
        return Ok(Default::default());
    }
    let rows = sqlx::query(
        "SELECT a.atom_id,
                (SELECT COUNT(*) FROM atoms n
                 WHERE n.embedding IS NOT NULL
                   AND n.embedding_status = 'ready'
                   AND n.domain = a.domain
                   AND n.project_id IS NOT DISTINCT FROM a.project_id
                   AND NOT n.archived
                   AND n.atom_id <> a.atom_id
                   AND (n.embedding <=> a.embedding) < $2) AS neighbour_count
         FROM atoms a
         WHERE a.atom_id = ANY($1) AND a.embedding IS NOT NULL"
    )
    .bind(atom_ids)
    .bind(radius)
    .fetch_all(&mut *conn)
    .await?;
    Ok(rows
        .into_iter()
        .map(|r| (r.get("atom_id"), r.get("neighbour_count")))
        .collect())
}

/// Recount every ready atom's novelty in a project under `radius`.
///
/// Returns the number of atoms updated.
pub async fn recount_project_novelty(pool: &PgPool, project_id: &str, radius: f64) -> Result<u64> {
    let result = sqlx::query(
        "UPDATE atoms a
         SET ph_novelty = (1.0::float8 / (1.0::float8 + (
             SELECT COUNT(*) FROM atoms n
             WHERE n.embedding IS NOT NULL
               AND n.embedding_status = 'ready'
               AND n.domain = a.domain
               AND n.project_id = a.project_id
               AND NOT n.archived
               AND n.atom_id <> a.atom_id
               AND (n.embedding <=> a.embedding) < $2
         )::float8))::real
         WHERE a.project_id = $1
           AND a.embedding IS NOT NULL
           AND a.embedding_status = 'ready'
           AND NOT a.archived"
    )
    .bind(project_id)
    .bind(radius)
    .execute(pool)
    .await?;
    Ok(result.rows_affected())
}

/// Below this, attraction is treated as gone — the same floor the old timer
/// decay used.
const ATTRACTION_DECAY_FLOOR: f64 = 0.001;

/// Multiply every other atom's attraction in the scope by `factor`: one
/// atom's worth of decay. The scope is the project, or for an atom outside any
/// project, the unscoped atoms of its domain.
///
/// Decay used to be a timer sweep that counted atoms per *domain* since a
/// `last_activity_at` it never advanced, so each sweep re-applied the whole
/// history (compounding) and projects sharing a domain decayed each other.
async fn decay_scope_attraction(
    conn: &mut sqlx::PgConnection,
    project_id: Option<&str>,
    domain: &str,
    new_atom_id: &str,
    factor: f64,
) -> Result<u64> {
    let result = sqlx::query(
        "UPDATE atoms
         SET ph_attraction = CASE
               WHEN ph_attraction * $1 < $2 THEN 0
               ELSE ph_attraction * $1
             END
         WHERE project_id IS NOT DISTINCT FROM $3
           AND ($3::text IS NOT NULL OR domain = $4)
           AND ph_attraction > 0
           AND atom_id <> $5
           AND NOT archived"
    )
    .bind(factor)
    .bind(ATTRACTION_DECAY_FLOOR)
    .bind(project_id)
    .bind(domain)
    .bind(new_atom_id)
    .execute(&mut *conn)
    .await?;
    Ok(result.rows_affected())
}

async fn apply_pheromone_updates(
    conn: &mut sqlx::PgConnection,
    updates: Vec<(String, &str, f64)>,
) -> Result<()> {
    if updates.is_empty() { return Ok(()); }

    // Merge updates per (atom_id, field) — last write wins
    let mut merged: std::collections::HashMap<(String, String), f64> = std::collections::HashMap::new();
    for (atom_id, field, value) in updates {
        merged.insert((atom_id, field.to_string()), value);
    }

    for ((atom_id, field), value) in merged {
        // ph_repulsion is accumulated across multiple negative-result events;
        // all other pheromone fields are computed fresh each time (overwrite is correct).
        let sql = if field == "ph_repulsion" {
            format!("UPDATE atoms SET {f} = LEAST({f} + $1, 10.0) WHERE atom_id = $2", f = field)
        } else {
            format!("UPDATE atoms SET {} = $1 WHERE atom_id = $2", field)
        };
        sqlx::query(&sql)
            .bind(value as f32)
            .bind(&atom_id)
            .execute(&mut *conn)
            .await?;
    }
    Ok(())
}

#[derive(Debug, Clone)]
struct ContradictionInfo {
    atom_id:          String,
    new_disagreement: f64,
}

#[derive(Debug, Clone)]
struct ReplicationInfo {
    atom_id: String,
}
