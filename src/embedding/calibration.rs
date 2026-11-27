//! Automatic cosine-radius calibration.
//!
//! # Why this exists
//!
//! Every neighbourhood operation in the hub — pheromone propagation, novelty
//! scoring, exploration-density sampling — needs a cosine-distance cutoff: "how
//! far away does an atom stop being a neighbour?". That cutoff used to be three
//! hand-tuned constants in `config.toml`, all sitting at 0.75, with a comment
//! admitting they were "empirically calibrated" for one particular corpus.
//!
//! Hand-tuning is unavoidable if you treat the radius as an absolute distance,
//! because the right value depends on things that change under you:
//!
//!   * the embedding dimension (640 today, whatever tomorrow),
//!   * which semantic encoder is configured (a real endpoint vs. the hash
//!     fallback produce wildly different distance scales),
//!   * the semantic/structured concatenation ratio,
//!   * and how densely the corpus has filled in — early on, everything is far
//!     from everything; after a few thousand atoms, the same absolute radius
//!     swallows half the graph.
//!
//! # What we do instead
//!
//! Stop expressing the knob as a distance and express it as an *intent*:
//! "a neighbourhood should contain roughly `target_neighbours` atoms". Then
//! derive the distance from the corpus.
//!
//! This is the k-dist heuristic used to pick DBSCAN's `eps`. For a random sample
//! of atoms we measure the distance to each one's k-th nearest neighbour, then
//! take a quantile (median by default) of those distances. That value is, by
//! construction, the radius at which a typical atom has about k neighbours.
//!
//! Because it is measured rather than declared, it re-derives itself for free
//! when the encoder, the dimension, or the corpus density changes.
//!
//! # Properties worth knowing
//!
//! * **Self-scaling.** As the corpus densifies the k-dist distribution shifts
//!   down, so the radius shrinks and neighbourhoods stay ~k atoms instead of
//!   growing without bound.
//! * **Robust.** A median (not a mean) over the sample, so a handful of
//!   duplicate or outlier atoms cannot drag the radius around.
//! * **Bounded.** The result is clamped to `[min, max]`, so a pathological
//!   corpus cannot produce a radius of 0 (nothing is ever a neighbour) or 2
//!   (everything is).
//! * **Bootstrapped.** Below `min_atoms` there is no distribution worth
//!   sampling, so we return `bootstrap` and say so. This is the cold-start case
//!   for a brand-new project.
//! * **Scoped.** Calibration is per-project when a project is given, because
//!   two projects on one hub can have very different corpus geometry. A
//!   project too small to sample uses `bootstrap`, never the global radius, and
//!   its k-dist is computed exactly rather than through the vector index.

use crate::config::RadiusConfig;
use crate::embedding::health::EmbeddingHealth;
use crate::error::Result;
use sqlx::{PgPool, Row};
use std::collections::HashMap;
use std::sync::Arc;
use tokio::sync::RwLock;
use tracing::{debug, info};

/// A calibrated radius plus enough provenance to explain where it came from.
#[derive(Debug, Clone, PartialEq)]
pub struct CalibratedRadius {
    /// The cosine distance to use as a neighbourhood cutoff.
    pub radius: f64,
    /// How the value was arrived at.
    pub source: RadiusSource,
    /// Atoms with *trustworthy* embeddings in the calibration scope. Excludes
    /// hash-fallback rows, which are counted separately in `degraded_atoms`.
    pub corpus_size: i64,
    /// Atoms actually sampled (0 when not measured).
    pub sampled: i64,
    /// Atoms in scope whose embedding used the hash fallback. Non-zero means the
    /// corpus is contaminated and `source` is [`RadiusSource::Degraded`].
    pub degraded_atoms: i64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RadiusSource {
    /// Measured from the corpus's k-dist distribution.
    Measured,
    /// Corpus too small to measure; `bootstrap` value used.
    Bootstrap,
    /// Operator pinned the radius via `mode = "fixed"`.
    Fixed,
    /// Measured value fell outside `[min, max]` and was clamped.
    Clamped,
    /// Semantic embeddings are degraded, so no number derived from this corpus
    /// means anything. See [`crate::embedding::health`].
    ///
    /// A k-dist measurement over hash vectors is a measurement of a random
    /// field: it returns a plausible distance with no relationship to semantic
    /// similarity. Reporting that as `measured` is the exact failure this
    /// variant exists to make impossible.
    Degraded,
}

impl RadiusSource {
    pub fn as_str(&self) -> &'static str {
        match self {
            RadiusSource::Measured => "measured",
            RadiusSource::Bootstrap => "bootstrap",
            RadiusSource::Fixed => "fixed",
            RadiusSource::Clamped => "clamped",
            RadiusSource::Degraded => "degraded",
        }
    }

    /// Whether the radius can be trusted as a property of the corpus.
    pub fn is_trustworthy(&self) -> bool {
        matches!(self, RadiusSource::Measured | RadiusSource::Fixed)
    }
}

/// Scope a calibration applies to. Distance geometry differs per project, so a
/// shared hub calibrates each project separately.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub enum RadiusScope {
    /// The whole corpus, across all projects.
    Global,
    /// One project's atoms.
    Project(String),
}

impl RadiusScope {
    fn project_filter(&self) -> Option<&str> {
        match self {
            RadiusScope::Global => None,
            RadiusScope::Project(id) => Some(id.as_str()),
        }
    }

    fn label(&self) -> &str {
        match self {
            RadiusScope::Global => "<global>",
            RadiusScope::Project(id) => id.as_str(),
        }
    }
}

/// Measures and caches neighbourhood radii.
///
/// Cheap to clone — the cache is shared. Read the current value with
/// [`RadiusCalibrator::radius`], which serves the cached value and never blocks
/// on a database round-trip; the periodic worker is what refreshes it.
#[derive(Clone)]
pub struct RadiusCalibrator {
    config: RadiusConfig,
    cache: Arc<RwLock<HashMap<RadiusScope, CalibratedRadius>>>,
    /// Shared with the encoder. When this says the semantic half has fallen back
    /// to statement hashes, no calibration over this corpus is reportable.
    health: EmbeddingHealth,
}

impl RadiusCalibrator {
    pub fn new(config: RadiusConfig) -> Self {
        Self {
            config,
            cache: Arc::new(RwLock::new(HashMap::new())),
            health: EmbeddingHealth::new(),
        }
    }

    /// Observe the process-wide encoder health, so a degraded encoder
    /// downgrades every calibration this calibrator reports.
    pub fn with_health(mut self, health: EmbeddingHealth) -> Self {
        self.health = health;
        self
    }

    pub fn config(&self) -> &RadiusConfig {
        &self.config
    }

    /// The current radius for `scope`, without touching the database.
    ///
    /// Before the first successful calibration this is the bootstrap value, so
    /// callers always get a usable number and never have to handle an `Option`.
    ///
    /// A project never borrows the global radius. It used to, which meant that
    /// on a hub reused for many runs each new project started on geometry
    /// measured from earlier projects' (denser) corpora, so the first run of a
    /// session behaved differently from every later one.
    pub async fn radius(&self, scope: &RadiusScope) -> f64 {
        if !self.config.auto {
            return self.config.fixed;
        }
        if let Some(hit) = self.cache.read().await.get(scope) {
            return hit.radius;
        }
        self.config.bootstrap
    }

    /// The radius for `scope` and where it came from, for reporting.
    pub async fn describe(&self, scope: &RadiusScope) -> (f64, RadiusSource, Option<CalibratedRadius>) {
        if !self.config.auto {
            return (self.config.fixed, RadiusSource::Fixed, None);
        }
        match self.current(scope).await {
            Some(c) => (c.radius, c.source, Some(c)),
            None => (self.config.bootstrap, RadiusSource::Bootstrap, None),
        }
    }

    /// Re-measure `scope` if its corpus has reached `min_atoms` and has not
    /// been measured yet, or has grown by `recalibrate_growth` since it was.
    ///
    /// Returns `(radius before, new calibration)` when a calibration ran.
    /// Driven by corpus growth rather than wall-clock: a two-minute simulated
    /// run and a two-day real one see the same radius at the same corpus size.
    pub async fn calibrate_if_grown(
        &self,
        pool: &PgPool,
        scope: &RadiusScope,
    ) -> Result<Option<(f64, CalibratedRadius)>> {
        if !self.config.auto {
            return Ok(None);
        }
        let corpus_size = count_embedded_atoms(pool, scope.project_filter()).await?;
        let needed = self.config.min_atoms.max(self.config.target_neighbours + 1) as i64;
        if corpus_size < needed {
            return Ok(None);
        }

        let due = match self.current(scope).await {
            // Measured before: re-measure on growth.
            Some(last) if last.sampled > 0 => {
                corpus_size as f64 >= last.corpus_size as f64 * self.config.recalibrate_growth
            }
            // Never measured (or only ever bootstrapped): measure now.
            _ => true,
        };
        if !due {
            return Ok(None);
        }

        let before = self.radius(scope).await;
        let after = self.calibrate(pool, scope).await?;
        Ok(Some((before, after)))
    }

    /// Recalibrate only the hub-wide radius. Projects are recalibrated on
    /// growth by the embedding worker, which also keeps their stored novelty
    /// consistent with the new radius; doing it here on a timer would change a
    /// project's radius mid-run behind the worker's back.
    pub async fn calibrate_global(&self, pool: &PgPool) -> Result<()> {
        if !self.config.auto {
            return Ok(());
        }
        self.calibrate(pool, &RadiusScope::Global).await?;
        Ok(())
    }

    /// Full calibration record for `scope`, if one has been computed.
    pub async fn current(&self, scope: &RadiusScope) -> Option<CalibratedRadius> {
        self.cache.read().await.get(scope).cloned()
    }

    /// Every calibration computed so far. For diagnostics endpoints.
    pub async fn snapshot(&self) -> Vec<(RadiusScope, CalibratedRadius)> {
        self.cache
            .read()
            .await
            .iter()
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect()
    }

    /// Measure the radius for `scope` and store it in the cache.
    pub async fn calibrate(&self, pool: &PgPool, scope: &RadiusScope) -> Result<CalibratedRadius> {
        let calibrated = self.measure(pool, scope).await?;

        let previous = self.cache.write().await.insert(scope.clone(), calibrated.clone());

        // Only log when the value actually moved — this runs on a timer and would
        // otherwise be pure noise.
        let changed = previous.as_ref().map(|p| p.radius) != Some(calibrated.radius);
        if changed {
            info!(
                "Calibrated neighbourhood radius for {}: {:.4} ({}, corpus={}, sampled={})",
                scope.label(),
                calibrated.radius,
                calibrated.source.as_str(),
                calibrated.corpus_size,
                calibrated.sampled,
            );
        } else {
            debug!(
                "Radius for {} unchanged at {:.4}",
                scope.label(),
                calibrated.radius
            );
        }

        Ok(calibrated)
    }

    /// Compute the radius for `scope` without caching it.
    pub async fn measure(&self, pool: &PgPool, scope: &RadiusScope) -> Result<CalibratedRadius> {
        if !self.config.auto {
            return Ok(CalibratedRadius {
                radius: self.config.fixed,
                source: RadiusSource::Fixed,
                corpus_size: 0,
                sampled: 0,
                degraded_atoms: 0,
            });
        }

        let project = scope.project_filter();
        // Both counts exclude/include on `embedding_degraded`: the k-dist
        // statistic is computed over clean atoms only, because a quantile taken
        // over hash vectors describes a random field rather than the corpus.
        let corpus_size = count_embedded_atoms(pool, project).await?;
        let degraded_atoms = count_degraded_atoms(pool, project).await?;

        // Two independent ways the corpus can be untrustworthy, and either is
        // disqualifying:
        //
        //   * the encoder degraded in *this* process (sticky, in memory), or
        //   * poisoned atoms are sitting in the database from an earlier run.
        //
        // The second is why this check is not just `health.is_degraded()`: a
        // restart clears the in-memory flag but not the corrupted vectors, and
        // a hub that forgets its corpus is poisoned across a restart is exactly
        // as misleading as one that never noticed.
        let untrustworthy = self.health.is_degraded() || degraded_atoms > 0;

        // k-th nearest neighbour needs at least k+1 atoms to exist at all, and a
        // handful of atoms produce a meaningless distribution regardless.
        let needed = self.config.min_atoms.max(self.config.target_neighbours + 1);
        if corpus_size < needed as i64 {
            debug!(
                "Corpus for {} has {} clean embedded atom(s), need {} to calibrate — using bootstrap {:.4}",
                scope.label(),
                corpus_size,
                needed,
                self.config.bootstrap
            );
            return Ok(CalibratedRadius {
                radius: self.config.bootstrap,
                source: if untrustworthy {
                    RadiusSource::Degraded
                } else {
                    RadiusSource::Bootstrap
                },
                corpus_size,
                sampled: 0,
                degraded_atoms,
            });
        }

        let measured = kth_neighbour_distance_quantile(
            pool,
            project,
            self.config.target_neighbours,
            self.config.sample_size,
            self.config.percentile,
        )
        .await?;

        let Some((raw, sampled)) = measured else {
            return Ok(CalibratedRadius {
                radius: self.config.bootstrap,
                source: if untrustworthy {
                    RadiusSource::Degraded
                } else {
                    RadiusSource::Bootstrap
                },
                corpus_size,
                sampled: 0,
                degraded_atoms,
            });
        };

        let clamped = raw.clamp(self.config.min, self.config.max);
        // Degradation outranks clamping: a clamped-but-clean radius is a usable
        // number that hit a guard rail, whereas a degraded one is not a
        // measurement at all. Reporting `clamped` here would imply the value
        // came from the corpus's real geometry.
        let source = if untrustworthy {
            RadiusSource::Degraded
        } else if (clamped - raw).abs() > f64::EPSILON {
            RadiusSource::Clamped
        } else {
            RadiusSource::Measured
        };

        Ok(CalibratedRadius {
            radius: clamped,
            source,
            corpus_size,
            sampled,
            degraded_atoms,
        })
    }

    /// Recalibrate the global corpus plus every project with enough atoms.
    ///
    /// Returns the number of scopes recalibrated.
    pub async fn calibrate_all(&self, pool: &PgPool) -> Result<usize> {
        if !self.config.auto {
            return Ok(0);
        }

        let mut done = 0usize;
        self.calibrate(pool, &RadiusScope::Global).await?;
        done += 1;

        for project_id in projects_with_embeddings(pool).await? {
            self.calibrate(pool, &RadiusScope::Project(project_id)).await?;
            done += 1;
        }

        Ok(done)
    }
}

/// Atoms that can be trusted to describe the corpus's real geometry.
///
/// Note this is deliberately *narrower* than the set of atoms that participate
/// in a neighbourhood query. Degraded atoms are still returned as neighbours —
/// they were published, they exist, and silently hiding them from agents would
/// be its own kind of lie. But they must not contribute to a statistic that
/// claims to describe semantic distance, so calibration skips them.
async fn count_embedded_atoms(pool: &PgPool, project_id: Option<&str>) -> Result<i64> {
    let count: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM atoms
         WHERE embedding IS NOT NULL
           AND embedding_status = 'ready'
           AND NOT embedding_degraded
           AND NOT retracted AND NOT archived
           AND ($1::text IS NULL OR project_id = $1)",
    )
    .bind(project_id)
    .fetch_one(pool)
    .await?;
    Ok(count)
}

/// Atoms in scope that were embedded with the hash fallback.
async fn count_degraded_atoms(pool: &PgPool, project_id: Option<&str>) -> Result<i64> {
    let count: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM atoms
         WHERE embedding IS NOT NULL
           AND embedding_status = 'ready'
           AND embedding_degraded
           AND NOT retracted AND NOT archived
           AND ($1::text IS NULL OR project_id = $1)",
    )
    .bind(project_id)
    .fetch_one(pool)
    .await?;
    Ok(count)
}

/// Projects that have at least one embedded atom.
async fn projects_with_embeddings(pool: &PgPool) -> Result<Vec<String>> {
    let rows = sqlx::query(
        "SELECT DISTINCT project_id FROM atoms
         WHERE project_id IS NOT NULL
           AND embedding IS NOT NULL
           AND embedding_status = 'ready'
           AND NOT retracted AND NOT archived",
        // Deliberately *not* filtered on embedding_degraded: a project whose
        // atoms are all degraded still needs a calibration record, so that
        // /health can report it as degraded rather than omitting it entirely.
    )
    .fetch_all(pool)
    .await?;
    Ok(rows.into_iter().map(|r| r.get("project_id")).collect())
}

/// The k-dist statistic: for `sample_size` randomly chosen atoms, the cosine
/// distance to each one's `k`-th nearest neighbour, reduced to one `percentile`.
///
/// Returns `None` when no sampled atom had a k-th neighbour.
///
/// The inner `ORDER BY embedding <=> s.embedding` is an index-ordered scan, so
/// this rides the HNSW index rather than doing a cross join.
async fn kth_neighbour_distance_quantile(
    pool: &PgPool,
    project_id: Option<&str>,
    k: usize,
    sample_size: usize,
    percentile: f64,
) -> Result<Option<(f64, i64)>> {
    // The k-th nearest *other* atom is at offset k-1 once self is excluded.
    let offset = k.saturating_sub(1) as i64;

    // Project scope is computed exactly over a materialised copy of the
    // project's atoms. Against the table itself the planner uses the HNSW
    // index, which returns the ~40 nearest atoms hub-wide and only then
    // filters by project: once other projects' atoms crowd a neighbourhood,
    // the k-th in-project neighbour is missed or wrong. A materialised CTE
    // cannot use the index, so every distance is computed.
    if project_id.is_some() {
        let row = sqlx::query(
            "WITH proj AS MATERIALIZED (
                 SELECT atom_id, embedding FROM atoms
                 WHERE embedding IS NOT NULL
                   AND embedding_status = 'ready'
                   AND NOT embedding_degraded
                   AND NOT retracted AND NOT archived
                   AND project_id = $1
             ),
             sample AS (
                 SELECT atom_id, embedding FROM proj
                 ORDER BY random()
                 LIMIT $2
             ),
             kdist AS (
                 SELECT (
                     SELECT p.embedding <=> s.embedding
                     FROM proj p
                     WHERE p.atom_id <> s.atom_id
                     ORDER BY p.embedding <=> s.embedding
                     OFFSET $3 LIMIT 1
                 ) AS d
                 FROM sample s
             )
             SELECT
                 percentile_cont($4) WITHIN GROUP (ORDER BY d) AS quantile,
                 COUNT(d) AS sampled
             FROM kdist",
        )
        .bind(project_id)
        .bind(sample_size as i64)
        .bind(offset)
        .bind(percentile)
        .fetch_optional(pool)
        .await?;

        let Some(row) = row else { return Ok(None) };
        let sampled: i64 = row.try_get("sampled").unwrap_or(0);
        let quantile: Option<f64> = row.try_get("quantile").unwrap_or(None);
        return match quantile {
            Some(q) if sampled > 0 => Ok(Some((q, sampled))),
            _ => Ok(None),
        };
    }

    let row = sqlx::query(
        "WITH sample AS (
             SELECT atom_id, embedding FROM atoms
             WHERE embedding IS NOT NULL
               AND embedding_status = 'ready'
               AND NOT embedding_degraded
               AND NOT retracted AND NOT archived
               AND ($1::text IS NULL OR project_id = $1)
             ORDER BY random()
             LIMIT $2
         ),
         kdist AS (
             SELECT (
                 SELECT a.embedding <=> s.embedding
                 FROM atoms a
                 WHERE a.atom_id <> s.atom_id
                   AND a.embedding IS NOT NULL
                   AND a.embedding_status = 'ready'
                   AND NOT a.embedding_degraded
                   AND NOT a.retracted AND NOT a.archived
                   AND ($1::text IS NULL OR a.project_id = $1)
                 ORDER BY a.embedding <=> s.embedding
                 OFFSET $3 LIMIT 1
             ) AS d
             FROM sample s
         )
         SELECT
             percentile_cont($4) WITHIN GROUP (ORDER BY d) AS quantile,
             COUNT(d) AS sampled
         FROM kdist",
    )
    .bind(project_id)
    .bind(sample_size as i64)
    .bind(offset)
    .bind(percentile)
    .fetch_optional(pool)
    .await?;

    let Some(row) = row else { return Ok(None) };
    let sampled: i64 = row.try_get("sampled").unwrap_or(0);
    let quantile: Option<f64> = row.try_get("quantile").unwrap_or(None);

    match quantile {
        Some(q) if sampled > 0 => Ok(Some((q, sampled))),
        _ => Ok(None),
    }
}
