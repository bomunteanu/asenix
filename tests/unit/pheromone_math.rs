//! Unit tests for pheromone mathematics
//! 
//! Tests attraction boost calculation, novelty calculation, and contradiction effects
//! on pheromone components with defined deltas, caps, and normalizations.

use asenix::domain::pheromone::{attraction_boost, neighbourhood_attraction, per_atom_decay_factor, NeighbourAttraction, ObjectiveGoal, novelty, disagreement, decay_attraction, metrics_contradict, extract_metric_value, is_higher_better, suggestion_score, array_metric_names, extract_array_metric_value, is_array_metric_higher_better};
use serde_json::json;

#[test]
fn test_attraction_boost_with_improvement() {
    let boost = attraction_boost(0.95, Some(0.90), ObjectiveGoal::Maximize, 100.0, 1.0);
    assert!(boost > 0.0);
    assert!(boost <= 100.0);
}

#[test]
fn test_attraction_boost_no_improvement() {
    let boost = attraction_boost(0.85, Some(0.90), ObjectiveGoal::Maximize, 100.0, 1.0);
    assert_eq!(boost, 0.0);
}

#[test]
fn test_attraction_boost_no_prior_metric() {
    let boost = attraction_boost(0.95, None, ObjectiveGoal::Maximize, 100.0, 1.0);
    assert_eq!(boost, 1.0); // baseline_boost
}

#[test]
fn test_attraction_boost_negative_metrics() {
    // For a minimised metric (like log loss), more negative is better
    let boost = attraction_boost(-2.5, Some(-2.0), ObjectiveGoal::Minimize, 100.0, 1.0);
    assert!(boost > 0.0); // Should get boost for improvement
}

#[test]
fn test_attraction_boost_zero_baseline() {
    let boost = attraction_boost(0.5, Some(0.0), ObjectiveGoal::Maximize, 100.0, 1.0);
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
    let score = suggestion_score(4.0, 0.0, 0.25, 0.0, 0, 0.0);
    assert!((score - 1.0).abs() < 1e-9);
}

#[test]
fn test_suggestion_score_claim_dampening() {
    // Each active claim halves the denominator contribution.
    // 0 claims: score = novelty * (1+disagreement) * attraction / (1+repulsion) = 1.0
    // 1 claim:  same numerator / 2.0 = 0.5
    // 3 claims: same numerator / 4.0 = 0.25
    let base = suggestion_score(4.0, 0.0, 0.25, 0.0, 0, 0.0);
    let one_claim = suggestion_score(4.0, 0.0, 0.25, 0.0, 1, 0.0);
    let three_claims = suggestion_score(4.0, 0.0, 0.25, 0.0, 3, 0.0);

    assert!((base - 1.0).abs() < 1e-9);
    assert!((one_claim - 0.5).abs() < 1e-9);
    assert!((three_claims - 0.25).abs() < 1e-9);

    // Dampening produces strict ordering
    assert!(base > one_claim);
    assert!(one_claim > three_claims);
}

#[test]
fn test_suggestion_score_repulsion_reduces_score() {
    let no_repulsion = suggestion_score(4.0, 0.0, 0.25, 0.0, 0, 0.0);
    let with_repulsion = suggestion_score(4.0, 1.0, 0.25, 0.0, 0, 0.0);
    assert!(no_repulsion > with_repulsion);
    // repulsion=1 → denominator doubles → score halves
    assert!((with_repulsion - no_repulsion / 2.0).abs() < 1e-9);
}

#[test]
fn test_suggestion_score_disagreement_amplifies_score() {
    let no_disagree = suggestion_score(4.0, 0.0, 0.25, 0.0, 0, 0.0);
    let with_disagree = suggestion_score(4.0, 0.0, 0.25, 1.0, 0, 0.0);
    // disagreement=1 → (1+1)=2 in numerator → score doubles
    assert!((with_disagree - no_disagree * 2.0).abs() < 1e-9);
}

#[test]
fn test_suggestion_score_claim_dampening_ordering() {
    // Atom A: high attraction but 5 active claims
    // Atom B: lower attraction but 0 claims
    // B should rank above A if its undampened score exceeds A's dampened score.
    let atom_a = suggestion_score(10.0, 0.0, 0.5, 0.0, 5, 0.0); // 10 * 0.5 / 6 ≈ 0.833
    let atom_b = suggestion_score(3.0, 0.0, 0.5, 0.0, 0, 0.0);  // 3 * 0.5 / 1  = 1.5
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

// ── Repair 1: attraction is driven by the oriented project objective ─────────
//
// The direction used to be guessed from the sign of the neighbourhood best, so
// a minimised loss earned a boost for getting worse and a maximised negative
// metric earned nothing for improving. Each sign × direction case is pinned.

#[test]
fn minimised_positive_objective_is_boosted_when_it_improves() {
    // loss 0.30 -> 0.25 is a 1/6 relative improvement
    let boost = attraction_boost(0.25, Some(0.30), ObjectiveGoal::Minimize, 100.0, 1.0);
    assert!((boost - (0.05 / 0.30)).abs() < 1e-12, "got {boost}");
}

#[test]
fn minimised_positive_objective_is_not_boosted_when_it_gets_worse() {
    // loss 0.30 -> 0.60 used to earn a boost of 1.0
    let boost = attraction_boost(0.60, Some(0.30), ObjectiveGoal::Minimize, 100.0, 1.0);
    assert_eq!(boost, 0.0);
}

#[test]
fn maximised_negative_objective_is_boosted_when_it_improves() {
    // log-likelihood -2.0 -> -1.5 used to earn nothing
    let boost = attraction_boost(-1.5, Some(-2.0), ObjectiveGoal::Maximize, 100.0, 1.0);
    assert!((boost - 0.25).abs() < 1e-12, "got {boost}");
    let worse = attraction_boost(-2.5, Some(-2.0), ObjectiveGoal::Maximize, 100.0, 1.0);
    assert_eq!(worse, 0.0);
}

#[test]
fn minimised_negative_objective_is_boosted_when_it_improves() {
    let boost = attraction_boost(-2.0, Some(-1.5), ObjectiveGoal::Minimize, 100.0, 1.0);
    assert!((boost - (0.5 / 1.5)).abs() < 1e-12, "got {boost}");
    let worse = attraction_boost(-1.0, Some(-1.5), ObjectiveGoal::Minimize, 100.0, 1.0);
    assert_eq!(worse, 0.0);
}

#[test]
fn objective_goal_parses_and_rejects_typos() {
    assert_eq!("maximize".parse::<ObjectiveGoal>().unwrap(), ObjectiveGoal::Maximize);
    assert_eq!(" Minimize ".parse::<ObjectiveGoal>().unwrap(), ObjectiveGoal::Minimize);
    assert!("minimise".parse::<ObjectiveGoal>().is_err());
}

#[test]
fn neighbourhood_best_is_chosen_by_the_goal() {
    // Minimising: the best neighbour is the 0.20 one, so 0.25 is not an
    // improvement even though it beats 0.40.
    let nbrs = [
        NeighbourAttraction { attraction: 1.0, objective: Some(0.40) },
        NeighbourAttraction { attraction: 1.0, objective: Some(0.20) },
    ];
    let out = neighbourhood_attraction(Some(0.25), &nbrs, ObjectiveGoal::Minimize, 100.0, 1.0);
    assert_eq!(out.boost, 0.0);
    let out = neighbourhood_attraction(Some(0.10), &nbrs, ObjectiveGoal::Minimize, 100.0, 1.0);
    assert!((out.boost - 0.5).abs() < 1e-12, "0.20 -> 0.10 is a 50% improvement, got {}", out.boost);
}

#[test]
fn a_new_atom_without_the_objective_boosts_nothing() {
    let nbrs = [NeighbourAttraction { attraction: 2.0, objective: Some(0.5) }];
    let out = neighbourhood_attraction(None, &nbrs, ObjectiveGoal::Maximize, 100.0, 1.0);
    assert_eq!(out.boost, 0.0);
    assert_eq!(out.neighbour_attraction, vec![2.0]);
    assert_eq!(out.new_atom_attraction, 2.0, "still inherits the neighbourhood mean");
}

// ── Repair 2: the improving atom is credited ─────────────────────────────────

#[test]
fn improving_atom_inherits_the_post_boost_neighbourhood_mean() {
    let nbrs = [
        NeighbourAttraction { attraction: 1.0, objective: Some(0.80) },
        NeighbourAttraction { attraction: 3.0, objective: Some(0.70) },
    ];
    // 0.80 -> 0.88: boost 0.1. Pre-boost mean 2.0, post-boost mean 2.1.
    let out = neighbourhood_attraction(Some(0.88), &nbrs, ObjectiveGoal::Maximize, 100.0, 1.0);
    assert!((out.boost - 0.1).abs() < 1e-12);
    assert!((out.neighbour_attraction[0] - 1.1).abs() < 1e-12);
    assert!((out.neighbour_attraction[1] - 3.1).abs() < 1e-12);
    assert!((out.new_atom_attraction - 2.1).abs() < 1e-12, "got {}", out.new_atom_attraction);
}

#[test]
fn neighbours_one_and_three_boost_half_gives_two_and_a_half() {
    let nbrs = [
        NeighbourAttraction { attraction: 1.0, objective: Some(1.0) },
        NeighbourAttraction { attraction: 3.0, objective: Some(1.0) },
    ];
    let out = neighbourhood_attraction(Some(1.5), &nbrs, ObjectiveGoal::Maximize, 100.0, 1.0);
    assert!((out.boost - 0.5).abs() < 1e-12);
    assert!((out.new_atom_attraction - 2.5).abs() < 1e-12);
}

#[test]
fn a_pioneer_with_no_neighbours_starts_at_zero_attraction() {
    let out = neighbourhood_attraction(Some(0.9), &[], ObjectiveGoal::Maximize, 100.0, 1.0);
    assert_eq!(out.new_atom_attraction, 0.0);
    assert!(out.neighbour_attraction.is_empty());
}

// ── Repair 3: the attraction floor keeps unboosted atoms rankable ────────────

#[test]
fn zero_attraction_atoms_are_ranked_by_their_other_factors() {
    let sparse = suggestion_score(0.0, 0.0, 1.0, 0.0, 0, 0.05);
    let dense = suggestion_score(0.0, 0.0, 0.2, 0.0, 0, 0.05);
    assert!(sparse > 0.0 && dense > 0.0, "a floor must keep the product off zero");
    assert!(sparse > dense, "novelty 1.0 must outrank novelty 0.2: {sparse} vs {dense}");
    // Without the floor both tie at exactly zero.
    assert_eq!(suggestion_score(0.0, 0.0, 1.0, 0.0, 0, 0.0), 0.0);
}

#[test]
fn the_floor_is_additive_so_ordering_by_attraction_is_preserved() {
    let low = suggestion_score(0.01, 0.0, 0.5, 0.0, 0, 0.05);
    let high = suggestion_score(0.02, 0.0, 0.5, 0.0, 0, 0.05);
    assert!(high > low);
}

// ── Repair 8: decay is per atom published ────────────────────────────────────

#[test]
fn per_atom_decay_halves_attraction_after_one_half_life_of_publishes() {
    let f = per_atom_decay_factor(50.0);
    let after = (0..50).fold(1.0_f64, |a, _| a * f);
    assert!((after - 0.5).abs() < 1e-12, "got {after}");
    let after_100 = (0..100).fold(1.0_f64, |a, _| a * f);
    assert!((after_100 - 0.25).abs() < 1e-12, "no compounding beyond 2^-2, got {after_100}");
}
