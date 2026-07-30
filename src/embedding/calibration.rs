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
//!   two projects on one hub can have very different corpus geometry. Falls back
//!   to the global corpus when a project is too small to sample.

use crate::config::RadiusConfig;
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
    /// Atoms with usable embeddings in the calibration scope.
    pub corpus_size: i64,
    /// Atoms actually sampled (0 when not measured).
    pub sampled: i64,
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
}

impl RadiusSource {
    pub fn as_str(&self) -> &'static str {
        match self {
            RadiusSource::Measured => "measured",
            RadiusSource::Bootstrap => "bootstrap",
            RadiusSource::Fixed => "fixed",
            RadiusSource::Clamped => "clamped",
        }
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
}

impl RadiusCalibrator {
    pub fn new(config: RadiusConfig) -> Self {
        Self {
            config,
            cache: Arc::new(RwLock::new(HashMap::new())),
        }
    }

    pub fn config(&self) -> &RadiusConfig {
        &self.config
    }

    /// The current radius for `scope`, without touching the database.
    ///
    /// Before the first successful calibration this is the bootstrap value, so
    /// callers always get a usable number and never have to handle an `Option`.
    pub async fn radius(&self, scope: &RadiusScope) -> f64 {
        if !self.config.auto {
            return self.config.fixed;
        }
        if let Some(hit) = self.cache.read().await.get(scope) {
            return hit.radius;
        }
        // Fall back to the global calibration before giving up on bootstrap: a
        // new project on a warm hub is better served by the hub's geometry than
        // by a hardcoded constant.
        if !matches!(scope, RadiusScope::Global) {
            if let Some(global) = self.cache.read().await.get(&RadiusScope::Global) {
                return global.radius;
            }
        }
        self.config.bootstrap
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
            });
        }

        let project = scope.project_filter();
        let corpus_size = count_embedded_atoms(pool, project).await?;

        // k-th nearest neighbour needs at least k+1 atoms to exist at all, and a
        // handful of atoms produce a meaningless distribution regardless.
        let needed = self.config.min_atoms.max(self.config.target_neighbours + 1);
        if corpus_size < needed as i64 {
            debug!(
                "Corpus for {} has {} embedded atom(s), need {} to calibrate — using bootstrap {:.4}",
                scope.label(),
                corpus_size,
                needed,
                self.config.bootstrap
            );
            return Ok(CalibratedRadius {
                radius: self.config.bootstrap,
                source: RadiusSource::Bootstrap,
                corpus_size,
                sampled: 0,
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
                source: RadiusSource::Bootstrap,
                corpus_size,
                sampled: 0,
            });
        };

        let clamped = raw.clamp(self.config.min, self.config.max);
        let source = if (clamped - raw).abs() > f64::EPSILON {
            RadiusSource::Clamped
        } else {
            RadiusSource::Measured
        };

        Ok(CalibratedRadius {
            radius: clamped,
            source,
            corpus_size,
            sampled,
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

/// Atoms that could participate in a neighbourhood query.
async fn count_embedded_atoms(pool: &PgPool, project_id: Option<&str>) -> Result<i64> {
    let count: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM atoms
         WHERE embedding IS NOT NULL
           AND embedding_status = 'ready'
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

    let row = sqlx::query(
        "WITH sample AS (
             SELECT atom_id, embedding FROM atoms
             WHERE embedding IS NOT NULL
               AND embedding_status = 'ready'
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
