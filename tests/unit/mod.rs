// Unit tests module

mod acceptance_rules;
mod project_tests;
mod atom_id_tests;
mod crypto_tests;
mod pheromone_math;
mod mcp_session_tests;
mod mcp_tools_tests;
mod mcp_resources_tests;
mod rate_limiter_tests;
mod condition_equivalence;
mod bounty_worker_tests;
mod claims_worker_tests;
mod decay_worker_tests;
pub mod phase6_sse_tests;
mod query_cluster_tests;
mod suggestions_tests;
mod artifact_processor_tests;
mod exploration_tests;
mod frontier_diversity_tests;
mod db_enum_tests;
mod condition_tests;
mod config_tests;
mod error_tests;
mod radius_calibration_tests;

/// The canonical test config, loaded from `tests/test_config.toml`.
///
/// Prefer this over restating a `Config` literal: several inline copies used to
/// exist across the suites and each broke independently whenever `config::Config`
/// gained a field. Mutate the returned value for test-specific settings.
pub fn test_config() -> asenix::config::Config {
    asenix::config::Config::load_from_file(&std::path::PathBuf::from("tests/test_config.toml"))
        .expect("tests/test_config.toml must parse; keep it in sync with config::Config")
}
mod artifact_tests;
