use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Config {
    pub hub: HubConfig,
    pub pheromone: PheromoneConfig,
    pub trust: TrustConfig,
    pub workers: WorkersConfig,
    pub acceptance: AcceptanceConfig,
    pub mcp: McpConfig,
    /// Neighbourhood radius policy. Optional: omit the `[radius]` section
    /// entirely and the defaults auto-calibrate.
    #[serde(default)]
    pub radius: RadiusConfig,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HubConfig {
    pub name: String,
    pub domain: String,
    pub listen_address: String,
    pub embedding_endpoint: String,
    pub embedding_model: String,
    pub embedding_dimension: usize,
    pub structured_vector_reserved_dims: usize,
    pub dims_per_numeric_key: usize,
    pub dims_per_categorical_key: usize,
    pub summary_llm_endpoint: Option<String>,
    pub summary_llm_model: Option<String>,
    pub artifact_storage_path: String,
    pub max_artifact_blob_bytes: u64,
    pub max_artifact_storage_per_agent_bytes: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PheromoneConfig {
    pub decay_half_life_atoms: u64,
    pub attraction_cap: f64,
    pub disagreement_threshold: f64,
    pub exploration_samples: u32,
    /// Added to attraction inside the suggestion score. Every atom starts at
    /// zero attraction, and a product with a zero factor ranks a young corpus
    /// as one big tie; the floor lets novelty, repulsion and claims order atoms
    /// nobody has boosted yet. Dimensionless, like the boosts themselves
    /// (relative improvements), so 0.05 reads as "a 5% improvement".
    #[serde(default = "default_attraction_floor")]
    pub attraction_floor: f64,
    /// How many top-scored atoms the pheromone (and surrogate) arm considers
    /// before sampling. Atoms below the cut can never be suggested.
    #[serde(default = "default_survey_candidate_cap")]
    pub survey_candidate_cap: usize,
}

fn default_attraction_floor() -> f64 {
    0.05
}

fn default_survey_candidate_cap() -> usize {
    100
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrustConfig {
    pub reliability_threshold: f64,
    pub independence_ancestry_depth: usize,
    pub probation_atom_count: usize,
    pub max_atoms_per_hour: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorkersConfig {
    pub embedding_pool_size: usize,
    pub decay_interval_minutes: u64,
    pub claim_ttl_hours: u64,
    pub staleness_check_interval_minutes: u64,
    pub bounty_needed_novelty_threshold: f64,
    pub bounty_sparse_region_max_atoms: i64,
    pub lifecycle_check_interval_minutes: u64,
    pub metrics_collection_interval_seconds: u64,
    /// Start the bounty worker. Its interval cannot express "never", and a
    /// simulation run must not have bounty atoms injected into its corpus.
    #[serde(default = "default_true")]
    pub bounty_enabled: bool,
    /// Start the emergence-metrics collector (global k-means every interval).
    #[serde(default = "default_true")]
    pub metrics_collector_enabled: bool,
    /// Number of k-means clusters for the frontier_diversity metric.
    /// Fixed k required for temporal comparability across the sweep — see
    /// src/metrics/diversity.rs module docs for the full rationale.
    /// Default 8: reflects ~5 independent axes in the llm_efficiency domain
    /// with slack for unexpected sub-regions.
    pub frontier_diversity_k: usize,
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AcceptanceConfig {
    pub required_provenance_fields: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct McpConfig {
    pub allowed_origins: Vec<String>,
}

/// How the hub decides what counts as a neighbour in embedding space.
///
/// The point of this section is that you should not have to set a cosine
/// distance by hand. State how many neighbours a neighbourhood ought to contain
/// and the hub measures the corresponding distance from its own corpus — see
/// `src/embedding/calibration.rs` for the method and why absolute distances do
/// not transfer between corpora.
///
/// Every field has a default; the whole section is optional.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct RadiusConfig {
    /// Measure the radius from the corpus (`true`, the default) or pin it to
    /// `fixed` (`false`).
    pub auto: bool,

    /// Radius used when `auto = false`. Ignored otherwise.
    pub fixed: f64,

    /// The actual knob: roughly how many atoms a neighbourhood should contain.
    /// Raise it for broader, better-connected neighbourhoods; lower it for
    /// tighter ones. This replaces tuning a distance by trial and error.
    pub target_neighbours: usize,

    /// Atoms sampled per calibration. Larger is steadier but costs more per
    /// refresh; the cost is `sample_size` index-ordered kNN probes.
    pub sample_size: usize,

    /// Which quantile of the k-dist distribution to take. 0.5 (median) makes a
    /// typical atom have about `target_neighbours` neighbours. Raising it toward
    /// 0.9 makes sure even sparse atoms find neighbours, at the cost of dense
    /// regions returning more.
    pub percentile: f64,

    /// Hard floor on the calibrated radius. Stops a corpus full of near
    /// duplicates from collapsing the radius to ~0, where nothing is a neighbour.
    pub min: f64,

    /// Hard ceiling. Cosine distance maxes out at 2.0; anything near that makes
    /// the entire corpus one neighbourhood.
    pub max: f64,

    /// Radius used before there are enough atoms to measure anything — the
    /// cold-start value for a brand-new project.
    pub bootstrap: f64,

    /// Minimum embedded atoms in scope before calibration is attempted.
    pub min_atoms: usize,

    /// A project is re-measured by the embedding worker once its embedded
    /// corpus has grown by this factor since the last measurement. Growth, not
    /// wall-clock, is what moves the k-dist distribution.
    pub recalibrate_growth: f64,

    /// How often the calibration worker refreshes the *global* radius.
    /// Projects are recalibrated on growth by the embedding worker instead.
    pub recalibrate_interval_minutes: u64,
}

impl RadiusConfig {
    /// Cosine distance is bounded by 2.0, so every radius here is checked against
    /// that rather than 1.0.
    pub fn validate(&self) -> anyhow::Result<()> {
        if self.target_neighbours == 0 {
            anyhow::bail!("radius.target_neighbours must be > 0");
        }
        if self.sample_size == 0 {
            anyhow::bail!("radius.sample_size must be > 0");
        }
        if self.percentile <= 0.0 || self.percentile > 1.0 {
            anyhow::bail!("radius.percentile must be in (0.0, 1.0]");
        }
        if self.min <= 0.0 || self.min > 2.0 {
            anyhow::bail!("radius.min must be in (0.0, 2.0]");
        }
        if self.max <= 0.0 || self.max > 2.0 {
            anyhow::bail!("radius.max must be in (0.0, 2.0]");
        }
        if self.min > self.max {
            anyhow::bail!(
                "radius.min ({}) must not exceed radius.max ({})",
                self.min,
                self.max
            );
        }
        if self.bootstrap <= 0.0 || self.bootstrap > 2.0 {
            anyhow::bail!("radius.bootstrap must be in (0.0, 2.0]");
        }
        if self.fixed <= 0.0 || self.fixed > 2.0 {
            anyhow::bail!("radius.fixed must be in (0.0, 2.0]");
        }
        if self.recalibrate_interval_minutes == 0 {
            anyhow::bail!("radius.recalibrate_interval_minutes must be > 0");
        }
        if !(self.recalibrate_growth > 1.0) {
            anyhow::bail!("radius.recalibrate_growth must be > 1.0");
        }
        Ok(())
    }
}

impl Default for RadiusConfig {
    fn default() -> Self {
        Self {
            auto: true,
            // Matches the value the three former hand-tuned radii had converged on,
            // so a hub pinned to `auto = false` behaves exactly as it did before.
            fixed: 0.75,
            target_neighbours: 5,
            sample_size: 200,
            percentile: 0.5,
            min: 0.05,
            max: 1.0,
            bootstrap: 0.75,
            min_atoms: 10,
            recalibrate_growth: 1.25,
            recalibrate_interval_minutes: 15,
        }
    }
}

impl Config {
    pub fn load_from_file(path: &PathBuf) -> anyhow::Result<Self> {
        let content = std::fs::read_to_string(path)?;
        let config: Config = toml::from_str(&content)?;
        Ok(config)
    }

    pub fn validate(&self) -> anyhow::Result<()> {
        if self.hub.embedding_dimension == 0 {
            anyhow::bail!("embedding_dimension must be > 0");
        }
        if self.hub.structured_vector_reserved_dims == 0 {
            anyhow::bail!("structured_vector_reserved_dims must be > 0");
        }
        if self.hub.dims_per_numeric_key == 0 {
            anyhow::bail!("dims_per_numeric_key must be > 0");
        }
        if self.hub.dims_per_categorical_key == 0 {
            anyhow::bail!("dims_per_categorical_key must be > 0");
        }
        if self.workers.embedding_pool_size > 32 {
            anyhow::bail!("embedding_pool_size must be <= 32");
        }
        if self.trust.reliability_threshold < 0.0 || self.trust.reliability_threshold > 1.0 {
            anyhow::bail!("reliability_threshold must be between 0.0 and 1.0");
        }
        
        // Validate pheromone configuration
        if self.pheromone.decay_half_life_atoms == 0 {
            anyhow::bail!("decay_half_life_atoms must be > 0");
        }
        if self.pheromone.attraction_cap <= 0.0 {
            anyhow::bail!("attraction_cap must be > 0");
        }
        if self.pheromone.disagreement_threshold < 0.0 || self.pheromone.disagreement_threshold > 1.0 {
            anyhow::bail!("disagreement_threshold must be between 0.0 and 1.0");
        }
        if self.pheromone.exploration_samples == 0 {
            anyhow::bail!("exploration_samples must be > 0");
        }
        if !(self.pheromone.attraction_floor >= 0.0) {
            anyhow::bail!("attraction_floor must be >= 0");
        }
        if self.pheromone.survey_candidate_cap == 0 {
            anyhow::bail!("survey_candidate_cap must be > 0");
        }
        if self.workers.bounty_needed_novelty_threshold < 0.0 || self.workers.bounty_needed_novelty_threshold > 1.0 {
            anyhow::bail!("bounty_needed_novelty_threshold must be between 0.0 and 1.0");
        }

        self.radius.validate()?;

        Ok(())
    }

    pub fn total_embedding_dimension(&self) -> usize {
        self.hub.embedding_dimension + self.hub.structured_vector_reserved_dims
    }
}
