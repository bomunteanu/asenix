//! Unit tests for pheromone mathematics
//! 
//! Tests attraction boost calculation, novelty calculation, and contradiction effects
//! on pheromone components with defined deltas, caps, and normalizations.

use asenix::domain::pheromone::{attraction_boost, novelty, disagreement, decay_attraction, metrics_contradict, extract_metric_value, is_higher_better, suggestion_score, array_metric_names, extract_array_metric_value, is_array_metric_higher_better};
use serde_json::json;

#[test]
fn test_attraction_boost_with_improvement() {
    let boost = attraction_boost(0.95, Some(0.90), 100.0, 1.0);
    assert!(boost > 0.0);
    assert!(boost <= 100.0);
}

#[test]
fn test_attraction_boost_no_improvement() {
    let boost = attraction_boost(0.85, Some(0.90), 100.0, 1.0);
    assert_eq!(boost, 0.0);
}

#[test]
fn test_attraction_boost_no_prior_metric() {
    let boost = attraction_boost(0.95, None, 100.0, 1.0);
    assert_eq!(boost, 1.0); // baseline_boost
}

#[test]
fn test_attraction_boost_negative_metrics() {
    // For lower_better metrics (like log loss), more negative is better
    let boost = attraction_boost(-2.5, Some(-2.0), 100.0, 1.0);
    assert!(boost > 0.0); // Should get boost for improvement
}

#[test]
fn test_attraction_boost_zero_baseline() {
    let boost = attraction_boost(0.5, Some(0.0), 100.0, 1.0);
    assert_eq!(boost, 1.0); // baseline_boost when best is 0
}

#[test]
fn test_novelty() {
    let novelty_score = novelty(3); // 3 neighbours
    assert!(novelty_score >= 0.0);
    assert!(novelty_score <= 1.0);
}

#[test]
fn test_disagreement() {
    let disagreement_score = disagreement(6, 10); // 6 contradicts out of 10 total
    assert!(disagreement_score >= 0.0);
    assert!(disagreement_score <= 1.0);
    assert_eq!(disagreement_score, 0.6);
}

#[test]
fn test_decay_attraction() {
    let attraction = 10.0;
    let hours_elapsed = 24.0;
    let half_life_hours = 24.0;
    let floor_threshold = 0.01;
    let decayed = decay_attraction(attraction, hours_elapsed, half_life_hours, floor_threshold);
    assert!(decayed < attraction); // Should decay
    assert!(decayed >= 0.0);
}

#[test]
fn test_metrics_contradict() {
    let contradiction = metrics_contradict(0.95, 0.85, true, 0.1); // 10% threshold
    assert!(contradiction); // Should contradict (lower value for higher_better metric)
}

#[test]
fn test_extract_metric_value() {
    let metrics = json!({"accuracy": 0.95, "loss": 0.1});
    let accuracy = extract_metric_value(&metrics, "accuracy");
    assert!(accuracy.is_some());
    assert_eq!(accuracy.unwrap(), 0.95);
}

#[test]
fn test_is_higher_better() {
    let metrics = json!({"accuracy": 0.95, "accuracy_direction": "higher", "loss": 0.1, "loss_direction": "lower"});
    assert!(is_higher_better(&metrics, "accuracy"));
    assert!(!is_higher_better(&metrics, "loss"));
    assert!(is_higher_better(&metrics, "precision")); // defaults to true
}

#[test]
fn test_suggestion_score_basic() {
    // Without repulsion, disagreement, or claims: score = novelty * attraction
    let score = suggestion_score(4.0, 0.0, 0.25, 0.0, 0);
    assert!((score - 1.0).abs() < 1e-9);
}

#[test]
fn test_suggestion_score_claim_dampening() {
    // Each active claim halves the denominator contribution.
    // 0 claims: score = novelty * (1+disagreement) * attraction / (1+repulsion) = 1.0
    // 1 claim:  same numerator / 2.0 = 0.5
    // 3 claims: same numerator / 4.0 = 0.25
    let base = suggestion_score(4.0, 0.0, 0.25, 0.0, 0);
    let one_claim = suggestion_score(4.0, 0.0, 0.25, 0.0, 1);
    let three_claims = suggestion_score(4.0, 0.0, 0.25, 0.0, 3);

    assert!((base - 1.0).abs() < 1e-9);
    assert!((one_claim - 0.5).abs() < 1e-9);
    assert!((three_claims - 0.25).abs() < 1e-9);

    // Dampening produces strict ordering
    assert!(base > one_claim);
    assert!(one_claim > three_claims);
}

#[test]
fn test_suggestion_score_repulsion_reduces_score() {
    let no_repulsion = suggestion_score(4.0, 0.0, 0.25, 0.0, 0);
    let with_repulsion = suggestion_score(4.0, 1.0, 0.25, 0.0, 0);
    assert!(no_repulsion > with_repulsion);
    // repulsion=1 → denominator doubles → score halves
    assert!((with_repulsion - no_repulsion / 2.0).abs() < 1e-9);
}

#[test]
fn test_suggestion_score_disagreement_amplifies_score() {
    let no_disagree = suggestion_score(4.0, 0.0, 0.25, 0.0, 0);
    let with_disagree = suggestion_score(4.0, 0.0, 0.25, 1.0, 0);
    // disagreement=1 → (1+1)=2 in numerator → score doubles
    assert!((with_disagree - no_disagree * 2.0).abs() < 1e-9);
}

#[test]
fn test_suggestion_score_claim_dampening_ordering() {
    // Atom A: high attraction but 5 active claims
    // Atom B: lower attraction but 0 claims
    // B should rank above A if its undampened score exceeds A's dampened score.
    let atom_a = suggestion_score(10.0, 0.0, 0.5, 0.0, 5); // 10 * 0.5 / 6 ≈ 0.833
    let atom_b = suggestion_score(3.0, 0.0, 0.5, 0.0, 0);  // 3 * 0.5 / 1  = 1.5
    assert!(atom_b > atom_a);
}
// ── Metric wire shapes ────────────────────────────────────────────────────────
//
// Two shapes are in circulation: the array form the agent protocol in
// `templates/` documents, and the object form the rest of the tests use. The
// attraction engine reads metrics through these helpers, and a shape it does
// not understand does not raise — it reports "no metrics", which silently sets
// `ph_attraction` to zero for the whole corpus and collapses every suggestion
// score to zero with it. Measured on a 48-atom corpus before the fix: 48/48
// atoms at attraction 0.0 under the object form. Both shapes must work.

#[test]
fn array_metrics_are_read() {
    let m = json!([
        {"name": "val_accuracy", "value": 0.9889, "direction": "maximize"},
        {"name": "val_loss",     "value": 0.0421, "direction": "minimize"},
    ]);
    assert_eq!(extract_array_metric_value(&m, "val_accuracy"), Some(0.9889));
    assert_eq!(extract_array_metric_value(&m, "absent"), None);
    assert!(is_array_metric_higher_better(&m, "val_accuracy"));
    assert!(!is_array_metric_higher_better(&m, "val_loss"));
    let mut names = array_metric_names(&m);
    names.sort();
    assert_eq!(names, vec!["val_accuracy", "val_loss"]);
}

#[test]
fn object_metrics_are_read_by_the_same_helpers() {
    let m = json!({"val_accuracy": 0.9889, "val_loss": 0.0421});
    assert_eq!(extract_array_metric_value(&m, "val_accuracy"), Some(0.9889));
    assert_eq!(extract_array_metric_value(&m, "absent"), None);
    let mut names = array_metric_names(&m);
    names.sort();
    assert_eq!(names, vec!["val_accuracy", "val_loss"]);
}

#[test]
fn object_metric_names_exclude_direction_annotations() {
    // `<name>_direction` is an annotation read by `is_higher_better`, not a
    // measurement. Returning it as a metric name would have the attraction
    // engine compare direction strings as if they were numbers.
    let m = json!({"val_accuracy": 0.98, "val_accuracy_direction": "higher", "notes": "hi"});
    assert_eq!(array_metric_names(&m), vec!["val_accuracy"]);
}

#[test]
fn minimize_is_understood_as_lower_better() {
    // The agent protocol writes "minimize"; older callers write "lower_better".
    // Reading only one of them silently inverts the objective.
    let m = json!([{"name": "val_loss", "value": 0.04, "direction": "minimize"}]);
    assert!(!is_array_metric_higher_better(&m, "val_loss"));
    let m2 = json!([{"name": "val_loss", "value": 0.04, "direction": "lower_better"}]);
    assert!(!is_array_metric_higher_better(&m2, "val_loss"));
}

#[test]
fn absent_metrics_yield_no_names() {
    assert!(array_metric_names(&json!(null)).is_empty());
    assert!(array_metric_names(&json!("not metrics")).is_empty());
}
