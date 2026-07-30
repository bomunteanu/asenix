use crate::embedding::calibration::{RadiusCalibrator, RadiusScope};
use pgvector::Vector;
use sqlx::{PgPool, Row};
use std::time::Duration;
use tokio_util::sync::CancellationToken;
use tracing::{debug, error, info};

/// System agent ID used by the bounty worker when publishing bounty atoms.
const SYSTEM_AGENT_ID: &str = "system-bounty-worker";

/// Sentinel public key for the system agent. Not a valid Ed25519 key, so it can
/// never collide with a real agent's registration.
const SYSTEM_AGENT_PUBLIC_KEY: &str = "asenix-system-bounty-worker";

/// Minimum number of newer atoms in a synthesis atom's neighbourhood to trigger a synthesis bounty.
const STALENESS_THRESHOLD: usize = 20;

pub struct BountyWorker {
    pool: PgPool,
    novelty_threshold: f64,
    exploration_samples: u32,
    embedding_dimension: usize,
    sparse_region_max_atoms: i64,
    /// Supplies the neighbourhood/density radius, measured from the corpus.
    /// Replaces the former `exploration_density_radius` and
    /// `neighbourhood_radius` constants.
    calibrator: RadiusCalibrator,
}

impl BountyWorker {
    pub fn new(
        pool: PgPool,
        novelty_threshold: f64,
        exploration_samples: u32,
        embedding_dimension: usize,
        sparse_region_max_atoms: i64,
        calibrator: RadiusCalibrator,
    ) -> Self {
        Self {
            pool,
            novelty_threshold,
            exploration_samples,
            embedding_dimension,
            sparse_region_max_atoms,
            calibrator,
        }
    }

    /// The current radius for the whole corpus. The bounty worker reasons across
    /// domains, so it uses the global calibration.
    async fn radius(&self) -> f64 {
        self.calibrator.radius(&RadiusScope::Global).await
    }

    /// Is there already a live bounty pointing at `target_atom_id`?
    ///
    /// Both bounty ticks run on a timer against conditions that persist — a sparse
    /// region stays sparse, a stale synthesis stays stale — so without this check
    /// every tick published another copy of the same bounty forever. The
    /// `inspired_by` edge is what identifies the subject of a bounty.
    ///
    /// Retracted and archived bounties do not count, so a genuinely unresolved
    /// region can be re-flagged after an operator clears the old bounty.
    async fn bounty_already_open_for(&self, target_atom_id: &str) -> Result<bool, sqlx::Error> {
        sqlx::query_scalar(
            "SELECT EXISTS(
                 SELECT 1 FROM edges e
                 JOIN atoms b ON b.atom_id = e.source_id
                 WHERE e.target_id = $1
                   AND e.type = 'inspired_by'
                   AND b.type = 'bounty'
                   AND NOT b.retracted
                   AND NOT b.archived
             )",
        )
        .bind(target_atom_id)
        .fetch_one(&self.pool)
        .await
    }

    /// The project an atom belongs to, so a bounty about it lands in the same
    /// project. Bounties published with a NULL project_id are invisible to every
    /// project-scoped survey, which made them useless to the agents they were for.
    async fn project_of(&self, atom_id: &str) -> Option<String> {
        sqlx::query_scalar::<_, Option<String>>("SELECT project_id FROM atoms WHERE atom_id = $1")
            .bind(atom_id)
            .fetch_optional(&self.pool)
            .await
            .ok()
            .flatten()
            .flatten()
    }

    /// Ensure the system agent row exists so bounty atoms have a valid FK.
    ///
    /// `agents.public_key` carries its own UNIQUE constraint, so the conflict target
    /// is left unqualified: an `ON CONFLICT (agent_id)` clause only swallows a clash
    /// on the primary key and still raises on a duplicate public key. The key below
    /// is a fixed sentinel that no real agent can hold, since real agents register
    /// with a 32-byte Ed25519 public key.
    async fn ensure_system_agent(&self) -> Result<(), sqlx::Error> {
        sqlx::query(
            "INSERT INTO agents (agent_id, public_key, confirmed, created_at) \
             VALUES ($1, $2, true, NOW()) \
             ON CONFLICT DO NOTHING",
        )
        .bind(SYSTEM_AGENT_ID)
        .bind(SYSTEM_AGENT_PUBLIC_KEY.as_bytes())
        .execute(&self.pool)
        .await?;
        Ok(())
    }

    /// One full tick: find high-novelty domains, locate sparse regions, publish bounties.
    pub async fn run_bounty_tick(
        &self,
    ) -> Result<usize, Box<dyn std::error::Error + Send + Sync>> {
        self.ensure_system_agent().await?;

        let domain_stats = crate::db::queries::get_domain_novelty_stats(&self.pool).await?;

        if domain_stats.is_empty() {
            debug!("Bounty worker: no domains with atoms found, skipping tick");
            return Ok(0);
        }

        let mut bounties_published = 0usize;
        let density_radius = self.radius().await;
        let mut rng = {
            use rand::SeedableRng;
            rand::rngs::StdRng::from_os_rng()
        };

        for (domain, mean_novelty) in domain_stats {
            if mean_novelty <= self.novelty_threshold {
                continue;
            }

            info!(
                "High-novelty domain '{}': mean_novelty={:.3} > threshold={:.3}",
                domain, mean_novelty, self.novelty_threshold
            );

            // Sample random vectors to find a sparse region within this domain.
            let mut sparse_nearest_atom_id: Option<String> = None;

            for _ in 0..self.exploration_samples {
                use rand::Rng;

                let raw: Vec<f32> = (0..self.embedding_dimension)
                    .map(|_| rng.random::<f32>() * 2.0 - 1.0)
                    .collect();

                let norm: f32 = raw.iter().map(|x| x * x).sum::<f32>().sqrt();
                if norm == 0.0 {
                    continue;
                }
                let random_vector: Vec<f32> = raw.iter().map(|x| x / norm).collect();

                let (nearest_atom_opt, atom_count) =
                    crate::db::queries::query_nearest_atom_with_density(
                        &self.pool,
                        random_vector,
                        density_radius as f32,
                    )
                    .await?;

                if atom_count < self.sparse_region_max_atoms {
                    if let Some(nearest) = nearest_atom_opt {
                        sparse_nearest_atom_id = Some(nearest.atom_id);
                        break;
                    }
                }
            }

            let nearest_atom_id = match sparse_nearest_atom_id {
                Some(id) => id,
                None => {
                    debug!(
                        "No sparse region found for domain '{}' after {} samples (all had >= {} nearby atoms)",
                        domain, self.exploration_samples, self.sparse_region_max_atoms
                    );
                    continue;
                }
            };

            // Don't republish a bounty for a region that already has one open.
            match self.bounty_already_open_for(&nearest_atom_id).await {
                Ok(true) => {
                    debug!(
                        "Domain '{}' already has an open bounty for the region near '{}' — skipping",
                        domain, nearest_atom_id
                    );
                    continue;
                }
                Ok(false) => {}
                Err(e) => {
                    // Failing open would reintroduce the duplicate-bounty loop, so
                    // skip this domain and retry on the next tick instead.
                    error!(
                        "Could not check for an existing bounty near '{}': {} — skipping to avoid a duplicate",
                        nearest_atom_id, e
                    );
                    continue;
                }
            }

            // Publish the bounty atom via the internal path — not via MCP.
            let atom_input = crate::domain::atom::AtomInput {
                atom_type: crate::domain::atom::AtomType::Bounty,
                domain: domain.clone(),
                // Inherit the region's project so project-scoped surveys can see it.
                project_id: self.project_of(&nearest_atom_id).await,
                statement: format!(
                    "Sparse region near atom {}: explore this area to expand knowledge coverage in domain '{}'.",
                    nearest_atom_id, domain
                ),
                conditions: serde_json::json!({}),
                metrics: None,
                provenance: serde_json::json!({
                    "parent_ids": [],
                    "code_hash": "system-bounty-worker",
                    "environment": "system"
                }),
                signature: vec![0u8; 64],
                artifact_tree_hash: None,
                artifact_inline: None,
            };

            match crate::db::queries::publish_atom(&self.pool, SYSTEM_AGENT_ID, atom_input).await {
                Ok(bounty_atom_id) => {
                    info!(
                        "Published bounty atom '{}' for domain '{}' (nearest atom: '{}')",
                        bounty_atom_id, domain, nearest_atom_id
                    );

                    // Add inspired_by edge from the new bounty atom to the nearest atom.
                    if let Err(e) = sqlx::query(
                        "INSERT INTO edges (source_id, target_id, type) \
                         VALUES ($1, $2, 'inspired_by') \
                         ON CONFLICT (source_id, target_id, type) DO NOTHING",
                    )
                    .bind(&bounty_atom_id)
                    .bind(&nearest_atom_id)
                    .execute(&self.pool)
                    .await
                    {
                        error!("Failed to insert inspired_by edge for bounty '{}': {}", bounty_atom_id, e);
                    }

                    bounties_published += 1;
                }
                Err(e) => {
                    error!(
                        "Failed to publish bounty atom for domain '{}': {}",
                        domain, e
                    );
                }
            }
        }

        Ok(bounties_published)
    }

    /// Scan stale synthesis atoms and publish synthesis bounty atoms with `inspired_by` edges.
    pub async fn run_synthesis_bounty_tick(
        &self,
    ) -> Result<usize, Box<dyn std::error::Error + Send + Sync>> {
        self.ensure_system_agent().await?;

        let synthesis_atoms = sqlx::query(
            "SELECT atom_id, embedding, created_at, domain FROM atoms
             WHERE type = 'synthesis' AND NOT retracted AND embedding_status = 'ready'",
        )
        .fetch_all(&self.pool)
        .await?;

        let mut bounties_published = 0usize;
        let neighbourhood_radius = self.radius().await;

        for row in synthesis_atoms {
            let synthesis_id: String = row.get("atom_id");
            let embedding: Option<Vector> = row.get("embedding");
            let created_at: chrono::DateTime<chrono::Utc> = row.get("created_at");
            let domain: String = row.get("domain");

            let Some(embedding) = embedding else { continue };

            // Find newer atoms in the neighbourhood (LIMIT 50 to bound memory).
            let newer_rows = sqlx::query(
                "SELECT atom_id FROM atoms
                 WHERE embedding IS NOT NULL
                   AND embedding_status = 'ready'
                   AND NOT retracted AND NOT archived
                   AND created_at > $1
                   AND embedding <=> $2 < $3
                 LIMIT 50",
            )
            .bind(created_at)
            .bind(&embedding)
            .bind(neighbourhood_radius)
            .fetch_all(&self.pool)
            .await?;

            let count = newer_rows.len();
            if count <= STALENESS_THRESHOLD {
                continue;
            }

            // A synthesis stays stale until someone re-synthesises it, so without
            // this check every tick published another bounty for the same synthesis.
            match self.bounty_already_open_for(&synthesis_id).await {
                Ok(true) => {
                    debug!(
                        "Synthesis '{}' already has an open synthesis bounty — skipping",
                        synthesis_id
                    );
                    continue;
                }
                Ok(false) => {}
                Err(e) => {
                    error!(
                        "Could not check for an existing synthesis bounty on '{}': {} — skipping to avoid a duplicate",
                        synthesis_id, e
                    );
                    continue;
                }
            }

            let newer_ids: Vec<String> = newer_rows.iter().map(|r| r.get("atom_id")).collect();

            info!(
                "Stale synthesis '{}': {} newer atoms in neighbourhood — publishing synthesis bounty",
                synthesis_id, count
            );

            let atom_input = crate::domain::atom::AtomInput {
                atom_type: crate::domain::atom::AtomType::Bounty,
                domain: domain.clone(),
                // Inherit the synthesis's project so project-scoped surveys see it.
                project_id: self.project_of(&synthesis_id).await,
                statement: format!(
                    "{} findings in this area — synthesis needed",
                    count
                ),
                conditions: serde_json::json!({}),
                metrics: None,
                provenance: serde_json::json!({
                    "parent_ids": [],
                    "code_hash": SYSTEM_AGENT_ID,
                    "environment": "system"
                }),
                signature: vec![0u8; 64],
                artifact_tree_hash: None,
                artifact_inline: None,
            };

            match crate::db::queries::publish_atom(&self.pool, SYSTEM_AGENT_ID, atom_input).await {
                Ok(bounty_id) => {
                    info!(
                        "Published synthesis bounty '{}' for stale region near '{}'",
                        bounty_id, synthesis_id
                    );
                    // Edge to the synthesis itself first: it names what the bounty is
                    // about, and it is what `bounty_already_open_for` matches on to
                    // stop the next tick republishing this same bounty.
                    if let Err(e) = sqlx::query(
                        "INSERT INTO edges (source_id, target_id, type) \
                         VALUES ($1, $2, 'inspired_by') \
                         ON CONFLICT (source_id, target_id, type) DO NOTHING",
                    )
                    .bind(&bounty_id)
                    .bind(&synthesis_id)
                    .execute(&self.pool)
                    .await
                    {
                        error!(
                            "Failed to link synthesis bounty '{}' to synthesis '{}': {} \
                             — the next tick may republish it",
                            bounty_id, synthesis_id, e
                        );
                    }
                    // Then edges to the newer findings that made it stale.
                    for nearby_id in &newer_ids {
                        if let Err(e) = sqlx::query(
                            "INSERT INTO edges (source_id, target_id, type) \
                             VALUES ($1, $2, 'inspired_by') \
                             ON CONFLICT (source_id, target_id, type) DO NOTHING",
                        )
                        .bind(&bounty_id)
                        .bind(nearby_id)
                        .execute(&self.pool)
                        .await
                        {
                            error!(
                                "Failed to insert inspired_by edge for synthesis bounty '{}': {}",
                                bounty_id, e
                            );
                        }
                    }
                    bounties_published += 1;
                }
                Err(e) => {
                    error!(
                        "Failed to publish synthesis bounty for stale region near '{}': {}",
                        synthesis_id, e
                    );
                }
            }
        }

        Ok(bounties_published)
    }

    /// Start the periodic bounty worker loop with cooperative shutdown.
    pub async fn start(self, interval_minutes: u64, cancel_token: CancellationToken) {
        let base = Duration::from_secs(interval_minutes * 60);
        loop {
            let sleep_dur = jittered_duration(base);
            tokio::select! {
                _ = tokio::time::sleep(sleep_dur) => {
                    match self.run_bounty_tick().await {
                        Ok(count) if count > 0 => {
                            info!("Bounty worker published {} exploration bounty atom(s)", count);
                        }
                        Ok(_) => {}
                        Err(e) => error!("Bounty worker tick failed: {}", e),
                    }
                    match self.run_synthesis_bounty_tick().await {
                        Ok(count) if count > 0 => {
                            info!("Bounty worker published {} synthesis bounty atom(s)", count);
                        }
                        Ok(_) => {}
                        Err(e) => error!("Synthesis bounty tick failed: {}", e),
                    }
                }
                _ = cancel_token.cancelled() => {
                    info!("Bounty worker shutting down");
                    break;
                }
            }
        }
    }
}

fn jittered_duration(base: Duration) -> Duration {
    use rand::{Rng, SeedableRng};
    let mut rng = rand::rngs::StdRng::from_os_rng();
    let factor: f64 = 0.8 + rng.random::<f64>() * 0.4;
    Duration::from_secs_f64(base.as_secs_f64() * factor)
}
