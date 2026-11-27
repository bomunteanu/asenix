use serde_json::Value;

/// Pheromone math functions - pure calculations with no side effects
///
/// MVP Simplifications (documented for future reference):
/// - Repulsion never decreases via superseding evidence
/// - Replication-weighted attraction is not implemented
/// - Custom scoring functions in get_suggestions are not supported
///
/// Which direction of a project's objective is better.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ObjectiveGoal {
    Maximize,
    Minimize,
}

impl ObjectiveGoal {
    pub fn as_str(&self) -> &'static str {
        match self {
            ObjectiveGoal::Maximize => "maximize",
            ObjectiveGoal::Minimize => "minimize",
        }
    }

    /// Map a raw objective value onto a scale where larger is always better.
    pub fn orient(&self, value: f64) -> f64 {
        match self {
            ObjectiveGoal::Maximize => value,
            ObjectiveGoal::Minimize => -value,
        }
    }
}

impl std::str::FromStr for ObjectiveGoal {
    type Err = String;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_ascii_lowercase().as_str() {
            "maximize" => Ok(ObjectiveGoal::Maximize),
            "minimize" => Ok(ObjectiveGoal::Minimize),
            other => Err(format!(
                "unknown objective goal '{}'; expected maximize or minimize",
                other
            )),
        }
    }
}

/// Compute attraction boost based on improvement of the objective.
///
/// `new_metric_value` and `neighbourhood_best` are raw objective values; `goal`
/// says which direction is better. The direction used to be guessed from the
/// sign of `best`, which rewarded a minimised loss for getting worse and gave a
/// maximised negative metric nothing for improving.
///
/// Returns the boost amount to be added to each neighbour's attraction: the
/// relative improvement over the neighbourhood best, capped at
/// `attraction_cap`, or `baseline_boost` when there is no usable baseline.
pub fn attraction_boost(
    new_metric_value: f64,
    neighbourhood_best: Option<f64>,
    goal: ObjectiveGoal,
    attraction_cap: f64,
    baseline_boost: f64,
) -> f64 {
    match neighbourhood_best {
        Some(best) => {
            if best == 0.0 {
                // Zero baseline - use configured baseline boost
                baseline_boost
            } else {
                let relative_improvement =
                    (goal.orient(new_metric_value) - goal.orient(best)) / best.abs();
                if relative_improvement > 0.0 {
                    relative_improvement.min(attraction_cap)
                } else {
                    0.0 // No boost for worse results
                }
            }
        }
        None => {
            // No neighbour reports the objective - first observation gets baseline boost
            baseline_boost
        }
    }
}

/// One existing neighbour as seen by [`neighbourhood_attraction`].
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct NeighbourAttraction {
    /// Current attraction.
    pub attraction: f64,
    /// The neighbour's value of the project objective, if it reports one.
    pub objective: Option<f64>,
}

/// Result of the attraction step for one newly embedded finding.
#[derive(Debug, Clone, PartialEq)]
pub struct AttractionOutcome {
    /// Boost applied to every neighbour (0 when the new atom did not improve).
    pub boost: f64,
    /// New attraction of each neighbour, in the order given.
    pub neighbour_attraction: Vec<f64>,
    /// Attraction the new atom starts with: the post-boost neighbourhood mean,
    /// or 0 when it has no neighbours.
    pub new_atom_attraction: f64,
}

/// The attraction maths for a newly embedded finding, without any I/O.
///
/// Only the project objective is read — side metrics used to drive attraction
/// too, and since per-neighbour writes are merged last-write-wins, whichever
/// metric happened to be iterated last decided the boost.
///
/// The new atom inherits the *post*-boost neighbourhood mean, so the atom that
/// produced an improvement is credited with it rather than starting below the
/// neighbours it just made more attractive.
pub fn neighbourhood_attraction(
    new_objective: Option<f64>,
    neighbours: &[NeighbourAttraction],
    goal: ObjectiveGoal,
    attraction_cap: f64,
    baseline_boost: f64,
) -> AttractionOutcome {
    let best = neighbours
        .iter()
        .filter_map(|n| n.objective)
        .reduce(|acc, v| if goal.orient(v) > goal.orient(acc) { v } else { acc });

    let boost = match new_objective {
        Some(v) => attraction_boost(v, best, goal, attraction_cap, baseline_boost),
        None => 0.0,
    };

    let neighbour_attraction: Vec<f64> = neighbours
        .iter()
        .map(|n| if boost > 0.0 { n.attraction + boost } else { n.attraction })
        .collect();

    let new_atom_attraction = if neighbour_attraction.is_empty() {
        0.0
    } else {
        neighbour_attraction.iter().sum::<f64>() / neighbour_attraction.len() as f64
    };

    AttractionOutcome {
        boost,
        neighbour_attraction,
        new_atom_attraction,
    }
}

/// Multiplier applied to every atom's attraction in a scope each time one atom
/// is published there, so attraction halves every `half_life_atoms` atoms.
pub fn per_atom_decay_factor(half_life_atoms: f64) -> f64 {
    (-std::f64::consts::LN_2 / half_life_atoms).exp()
}

/// Compute repulsion increment for negative results
/// Always returns 1.0 per spec
pub fn repulsion_increment() -> f64 {
    1.0
}

/// Compute novelty based on local atom density
/// Returns 1.0 / (1.0 + count) where count includes the atom itself
pub fn novelty(count: usize) -> f64 {
    1.0 / (1.0 + count as f64)
}

/// Compute disagreement ratio from contradicts edges
/// Returns contradicts_edges / total_edges, clamped to [0, 1]
pub fn disagreement(contradicts_edges: usize, total_edges: usize) -> f64 {
    if total_edges == 0 {
        0.0
    } else {
        (contradicts_edges as f64 / total_edges as f64).min(1.0)
    }
}

/// Apply exponential decay to attraction.
/// `elapsed` and `half_life` are in the same unit (atoms published in the domain).
/// Returns decayed value or 0.0 if below floor threshold.
pub fn decay_attraction(
    current_attraction: f64,
    atoms_elapsed: f64,
    half_life_atoms: f64,
    floor_threshold: f64,
) -> f64 {
    if current_attraction <= floor_threshold {
        return 0.0;
    }

    let decay_factor = (-2.0_f64.ln() / half_life_atoms) * atoms_elapsed;
    let decayed = current_attraction * decay_factor.exp();

    if decayed < floor_threshold {
        0.0
    } else {
        decayed
    }
}

/// Check if two metric values contradict based on direction and threshold
/// Returns true if contradiction detected (more than 10% difference in wrong direction)
pub fn metrics_contradict(
    value_a: f64,
    value_b: f64,
    higher_better: bool,
    contradiction_threshold: f64,
) -> bool {
    let relative_diff = if value_a == 0.0 {
        return false; // Avoid division by zero
    } else {
        (value_b - value_a).abs() / value_a.abs()
    };
    
    if relative_diff < contradiction_threshold {
        return false; // Within noise margin
    }
    
    match higher_better {
        true => value_b < value_a * (1.0 - contradiction_threshold),
        false => value_b > value_a * (1.0 + contradiction_threshold),
    }
}

/// Extract metric value from JSON metrics object
/// Returns None if metric not found or not a number
pub fn extract_metric_value(metrics: &Value, metric_name: &str) -> Option<f64> {
    metrics
        .get(metric_name)?
        .as_f64()
}

/// Extract a metric value, accepting either wire shape.
///
/// Two shapes are in circulation and both have to work here. The agent protocol
/// in `templates/` documents the array form
/// `[{"name": "accuracy", "value": 0.99, "direction": "maximize"}]`; the tests
/// and several older callers use the object form `{"accuracy": 0.99}`.
///
/// Accepting only one of them is not a neutral choice. The attraction engine
/// reads metrics through these helpers while `get_project_progress` reads them
/// through SQL, so a format either side does not understand does not error — it
/// silently reports "this atom has no metrics". Under the object form that made
/// `ph_attraction` exactly zero for every atom in the corpus, which drives the
/// whole suggestion score to zero and reduces the pheromone arm of the ablation
/// to an arbitrary tie-break. Both readers accept both shapes, the same
/// resolution already applied to the two artifact-tree manifest shapes.
pub fn extract_array_metric_value(metrics: &Value, metric_name: &str) -> Option<f64> {
    if let Some(arr) = metrics.as_array() {
        for m in arr {
            if m.get("name")?.as_str()? == metric_name {
                return m.get("value")?.as_f64();
            }
        }
        return None;
    }
    extract_metric_value(metrics, metric_name)
}

/// Check if metric direction is "higher_better", accepting either wire shape.
pub fn is_array_metric_higher_better(metrics: &Value, metric_name: &str) -> bool {
    let Some(arr) = metrics.as_array() else {
        return is_higher_better(metrics, metric_name);
    };
    for m in arr {
        if m.get("name").and_then(|n| n.as_str()) == Some(metric_name) {
            return m.get("direction")
                .and_then(|d| d.as_str())
                // "minimize" is what the agent protocol documents; "lower_better"
                // is the older spelling. Both mean the same thing, and reading
                // only one of them silently inverts the objective.
                .map(|d| d != "lower_better" && d != "minimize" && d != "lower")
                .unwrap_or(true);
        }
    }
    true
}

/// List all metric names, accepting either wire shape.
pub fn array_metric_names(metrics: &Value) -> Vec<String> {
    if let Some(arr) = metrics.as_array() {
        return arr
            .iter()
            .filter_map(|m| m.get("name")?.as_str().map(|s| s.to_string()))
            .collect();
    }
    // Object form. `<name>_direction` siblings are direction annotations read by
    // `is_higher_better`, not metrics of their own, and must not be returned as
    // names — doing so would have the attraction engine compare direction
    // strings as if they were measurements.
    match metrics.as_object() {
        Some(map) => map
            .iter()
            .filter(|(k, v)| v.is_number() && !k.ends_with("_direction"))
            .map(|(k, _)| k.clone())
            .collect(),
        None => vec![],
    }
}

/// Check if metric direction is "higher_better" from JSON metrics object
/// Defaults to true if not specified
pub fn is_higher_better(metrics: &Value, metric_name: &str) -> bool {
    // For MVP, we assume most metrics are higher_better unless explicitly marked
    // This could be extended to read from a metrics registry in future
    match metrics.get(format!("{}_direction", metric_name)) {
        Some(direction) => {
            direction.as_str().map(|s| s != "lower").unwrap_or(true)
        }
        None => true, // Default to higher_better
    }
}

/// Compute the composite suggestion score used to rank candidate atoms.
///
/// Formula: `novelty × (1 + disagreement) × (attraction + attraction_floor) / (1 + repulsion) / (1 + active_claims)`
///
/// `active_claims` is the number of currently-active, unexpired research-direction claims on
/// the atom. Each additional claim divides the effective score, dampening stampedes where many
/// agents pile into the same direction simultaneously.
///
/// `attraction_floor` (config `pheromone.attraction_floor`) keeps an unboosted atom from scoring
/// exactly zero. The survey SQL computes the same expression and binds the same config value.
pub fn suggestion_score(
    attraction: f64,
    repulsion: f64,
    novelty: f64,
    disagreement: f64,
    active_claims: u32,
    attraction_floor: f64,
) -> f64 {
    novelty * (1.0 + disagreement) * (attraction + attraction_floor)
        / (1.0 + repulsion)
        / (1.0 + active_claims as f64)
}

#[cfg(test)]
mod tests {
    use super::*;

    const MAX: ObjectiveGoal = ObjectiveGoal::Maximize;
    const MIN: ObjectiveGoal = ObjectiveGoal::Minimize;

    #[test]
    fn test_attraction_boost_with_improvement() {
        let boost = attraction_boost(0.88, Some(0.80), MAX, 100.0, 1.0);
        assert!((boost - 0.1).abs() < f32::EPSILON as f64);

        let boost_capped = attraction_boost(0.88, Some(0.80), MAX, 0.05, 1.0);
        assert!((boost_capped - 0.05).abs() < f32::EPSILON as f64);
    }

    #[test]
    fn test_attraction_boost_no_improvement() {
        let boost = attraction_boost(0.85, Some(0.90), MAX, 100.0, 1.0);
        assert_eq!(boost, 0.0);
    }

    #[test]
    fn test_attraction_boost_no_prior_metric() {
        let boost = attraction_boost(0.85, None, MAX, 100.0, 1.0);
        assert_eq!(boost, 1.0);
    }

    #[test]
    fn test_attraction_boost_zero_baseline() {
        let boost = attraction_boost(0.5, Some(0.0), MAX, 100.0, 1.0);
        assert_eq!(boost, 1.0);
    }

    #[test]
    fn test_attraction_boost_negative_metrics() {
        // For a minimised metric (like log loss), more negative is better
        let boost = attraction_boost(-2.5, Some(-2.0), MIN, 100.0, 1.0);
        assert!(boost > 0.0); // Should get boost for improvement
    }

    #[test]
    fn test_repulsion_increment() {
        assert_eq!(repulsion_increment(), 1.0);
    }

    #[test]
    fn test_novelty() {
        assert_eq!(novelty(0), 1.0);
        assert_eq!(novelty(1), 0.5);
        assert_eq!(novelty(9), 0.1);
        assert!((novelty(99) - 0.01).abs() < f32::EPSILON as f64);
    }

    #[test]
    fn test_disagreement() {
        assert_eq!(disagreement(0, 5), 0.0);
        assert_eq!(disagreement(2, 5), 0.4);
        assert_eq!(disagreement(5, 5), 1.0);
        assert_eq!(disagreement(0, 0), 0.0);
    }

    #[test]
    fn test_decay_attraction() {
        let half_life = 50.0; // 50 atoms published = one half-life

        // No activity → no decay
        let result = decay_attraction(10.0, 0.0, half_life, 0.001);
        assert_eq!(result, 10.0);

        // Exactly one half-life of domain activity → halved
        let result = decay_attraction(10.0, half_life, half_life, 0.001);
        assert!((result - 5.0).abs() < f32::EPSILON as f64);

        // Two half-lives → quartered
        let result = decay_attraction(10.0, half_life * 2.0, half_life, 0.001);
        assert!((result - 2.5).abs() < f32::EPSILON as f64);

        // Below floor → zeroed
        let result = decay_attraction(0.0005, half_life, half_life, 0.001);
        assert_eq!(result, 0.0);

        // Enormous activity → zeroed
        let result = decay_attraction(10.0, 10000.0, half_life, 0.001);
        assert_eq!(result, 0.0);
    }

    #[test]
    fn test_metrics_contradict() {
        // Higher better metrics
        assert!(metrics_contradict(0.90, 0.70, true, 0.1)); // 22% drop
        assert!(!metrics_contradict(0.847, 0.843, true, 0.1)); // Within 10%
        
        // Lower better metrics
        assert!(metrics_contradict(0.5, 0.8, false, 0.1)); // 60% increase
        assert!(!metrics_contradict(0.5, 0.55, false, 0.1)); // Within 10%
    }

    #[test]
    fn test_extract_metric_value() {
        let metrics = serde_json::json!({
            "f1": 0.85,
            "accuracy": 0.92,
            "loss": 0.3
        });
        
        assert_eq!(extract_metric_value(&metrics, "f1"), Some(0.85));
        assert_eq!(extract_metric_value(&metrics, "accuracy"), Some(0.92));
        assert_eq!(extract_metric_value(&metrics, "loss"), Some(0.3));
        assert_eq!(extract_metric_value(&metrics, "precision"), None);
        
        let metrics_str = serde_json::json!({
            "f1": "0.85"  // String, not number
        });
        assert_eq!(extract_metric_value(&metrics_str, "f1"), None);
    }

    #[test]
    fn test_is_higher_better() {
        let metrics = serde_json::json!({
            "f1": 0.85,
            "f1_direction": "higher",
            "loss": 0.3,
            "loss_direction": "lower"
        });
        
        assert!(is_higher_better(&metrics, "f1"));
        assert!(!is_higher_better(&metrics, "loss"));
        assert!(is_higher_better(&metrics, "accuracy")); // Default
    }
}
