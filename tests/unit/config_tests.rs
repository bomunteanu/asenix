//! Config parsing and validation.
//!
//! `tests/test_config.toml` is the canonical valid fixture. Validation cases mutate
//! a struct loaded from it rather than pasting another near-copy of the whole TOML —
//! stale inline copies are why these tests rotted the first time.

use asenix::config::Config;
use std::path::PathBuf;

fn valid_config() -> Config {
    Config::load_from_file(&PathBuf::from("tests/test_config.toml"))
        .expect("tests/test_config.toml must parse; keep it in sync with config::Config")
}

/// Write `contents` to a uniquely-named temp file. Tests run in parallel, so writing
/// a fixed filename into the CWD races.
fn temp_toml(contents: &str) -> tempfile::TempPath {
    use std::io::Write as _;
    let mut f = tempfile::Builder::new()
        .suffix(".toml")
        .tempfile()
        .expect("create temp file");
    f.write_all(contents.as_bytes()).expect("write temp toml");
    f.into_temp_path()
}

#[test]
fn parses_the_complete_valid_fixture() {
    let config = valid_config();

    assert_eq!(config.hub.name, "test-hub");
    assert_eq!(config.hub.domain, "test.asenix");
    assert_eq!(config.hub.embedding_dimension, 768);
    assert_eq!(config.hub.structured_vector_reserved_dims, 10);
    assert_eq!(config.hub.dims_per_numeric_key, 2);
    assert_eq!(config.hub.dims_per_categorical_key, 1);
    assert_eq!(config.pheromone.decay_half_life_atoms, 24);
    assert_eq!(config.trust.reliability_threshold, 0.7);
    assert_eq!(config.workers.embedding_pool_size, 4);
    assert_eq!(
        config.acceptance.required_provenance_fields,
        vec!["agent_id", "timestamp"]
    );
}

#[test]
fn the_valid_fixture_passes_validation() {
    valid_config()
        .validate()
        .expect("tests/test_config.toml must be a valid config");
}

#[test]
fn rejects_missing_required_field() {
    let path = temp_toml(
        r#"
[hub]
name = "test-hub"
# domain deliberately absent
listen_address = "127.0.0.1:3000"
"#,
    );
    assert!(
        Config::load_from_file(&path.to_path_buf()).is_err(),
        "a config missing [hub].domain must not parse"
    );
}

#[test]
fn rejects_wrong_value_type() {
    let path = temp_toml(
        r#"
[hub]
name = "test-hub"
domain = "test"
listen_address = "127.0.0.1:3000"
embedding_dimension = "not_a_number"
"#,
    );
    assert!(
        Config::load_from_file(&path.to_path_buf()).is_err(),
        "embedding_dimension must be rejected when it is not an integer"
    );
}

#[test]
fn validation_rejects_zero_embedding_dimension() {
    let mut config = valid_config();
    config.hub.embedding_dimension = 0;
    assert!(config.validate().is_err());
}

#[test]
fn validation_rejects_out_of_range_reliability_threshold() {
    let mut config = valid_config();
    config.trust.reliability_threshold = 1.5;
    assert!(config.validate().is_err());
}

#[test]
fn validation_rejects_oversized_embedding_pool() {
    let mut config = valid_config();
    config.workers.embedding_pool_size = 64;
    assert!(config.validate().is_err());
}

#[test]
fn validation_rejects_zero_decay_half_life() {
    let mut config = valid_config();
    config.pheromone.decay_half_life_atoms = 0;
    assert!(config.validate().is_err());
}

#[test]
fn total_embedding_dimension_is_semantic_plus_structured() {
    let config = valid_config();
    assert_eq!(
        config.total_embedding_dimension(),
        config.hub.embedding_dimension + config.hub.structured_vector_reserved_dims
    );
    assert_eq!(config.total_embedding_dimension(), 778); // 768 + 10
}

/// Keys added for stage 0 default to the previous behaviour when a config file
/// predates them, so existing deployments do not change.
#[test]
fn stage0_keys_default_to_previous_behaviour_when_absent() {
    let config = valid_config();
    assert_eq!(config.pheromone.survey_candidate_cap, 100);
    assert_eq!(config.pheromone.attraction_floor, 0.05);
    assert!(config.workers.bounty_enabled);
    assert!(config.workers.metrics_collector_enabled);
    assert_eq!(asenix::config::RadiusConfig::default().min_atoms, 10);
    assert_eq!(asenix::config::RadiusConfig::default().recalibrate_growth, 1.25);
}

#[test]
fn the_stage0_config_parses_and_validates() {
    let config = Config::load_from_file(&PathBuf::from("config.stage0.toml"))
        .expect("config.stage0.toml must parse");
    config.validate().expect("config.stage0.toml must validate");
    assert_eq!(config.hub.listen_address, "127.0.0.1:3100");
    assert!(!config.workers.bounty_enabled);
    assert!(!config.workers.metrics_collector_enabled);
    assert_eq!(config.pheromone.survey_candidate_cap, 1000);
    assert_eq!(config.radius.min, 0.001);
    assert_eq!(config.radius.min_atoms, 10);
    assert!(config.radius.sample_size >= 100_000);
}

#[test]
fn validation_rejects_non_growing_recalibration_and_bad_survey_knobs() {
    let mut c = valid_config();
    c.radius.recalibrate_growth = 1.0;
    assert!(c.validate().is_err());

    let mut c = valid_config();
    c.pheromone.attraction_floor = -0.1;
    assert!(c.validate().is_err());

    let mut c = valid_config();
    c.pheromone.survey_candidate_cap = 0;
    assert!(c.validate().is_err());
}
