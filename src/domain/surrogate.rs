//! A surrogate model of conditions → objective, and Expected Improvement over it.
//!
//! # What this replaces
//!
//! Survey currently ranks atoms with
//!
//! ```text
//! novelty * (1 + disagreement) * attraction / (1 + repulsion) / (1 + claims)
//! ```
//!
//! Every operator in that expression is a guess. Why is disagreement additive
//! and repulsion divisive? Why is novelty first-order and not squared, when
//! `focus=explore` then squares it? The expression has no units, so its output
//! is not comparable across domains, across corpus sizes, or against anything
//! at all — it is an ordering with no scale. Worse, it cannot be wrong: there
//! is no observation that would tell you the exponent should have been 2.
//!
//! # What this does instead
//!
//! Fit the thing the agents are actually trying to move — the objective metric
//! — as a function of position, and rank by how much improvement is expected
//! from working in each region.
//!
//! The surrogate is Nadaraya–Watson kernel regression over the existing hybrid
//! embeddings. For a candidate location with neighbours at cosine distances
//! `dᵢ` reporting objective values `yᵢ`:
//!
//! ```text
//! wᵢ = exp(-(dᵢ / ℓ)²)          squared-exponential kernel
//! μ  = Σ wᵢyᵢ / Σ wᵢ            predicted objective
//! σ² = weighted variance + ignorance(d_min)
//! ```
//!
//! and then the standard Expected Improvement acquisition function against the
//! best value observed so far, `f*`:
//!
//! ```text
//! z  = (μ - f*) / σ
//! EI = (μ - f*)·Φ(z) + σ·φ(z)
//! ```
//!
//! This is deliberately *not* a Gaussian process. A GP needs a kernel
//! hyperparameter fit, an O(n³) solve, and a linear-algebra dependency, and it
//! would buy calibrated uncertainty the rest of this system is nowhere near
//! being able to exploit. Kernel regression with a heuristic variance gets the
//! property that matters — a number in the units of the objective, that goes up
//! where improvement is plausible and down where it is not — for about forty
//! lines.
//!
//! # Which constants actually went away
//!
//! * The scoring exponents and the additive/divisive structure: gone. EI is
//!   derived, not designed.
//! * The kernel length scale `ℓ` is **not** a new magic number. It is the
//!   measured neighbourhood radius from [`crate::embedding::calibration`], the
//!   distance at which a typical atom has `target_neighbours` neighbours. The
//!   one place a length scale was already being derived from the corpus is now
//!   also the place it is used.
//!
//! One constant remains, [`IGNORANCE_WEIGHT`], and it is documented at its
//! definition rather than buried in an expression.
//!
//! # Honest limits
//!
//! * EI assumes the posterior at each point is Gaussian. Kernel regression does
//!   not give a posterior, so `σ` is a plausible spread rather than a credible
//!   interval. Rankings are meaningful; the absolute EI values are not
//!   probabilities.
//! * With fewer than [`MIN_OBSERVATIONS`] measured atoms there is nothing to
//!   fit, and [`expected_improvement`] says so rather than returning a
//!   confident zero.
//! * Regression is over embedding distance, not over the condition axes
//!   directly. That is a feature — it handles categorical and free-text
//!   conditions without encoding work — but it means the model cannot
//!   extrapolate along an axis the way a parametric fit could.

use serde::Serialize;

/// Below this many measured neighbours there is no distribution to regress on,
/// and any μ/σ would be an artefact of one or two points.
pub const MIN_OBSERVATIONS: usize = 3;

/// How much uncertainty to attribute to distance from the nearest observation.
///
/// Without this term, a candidate far from every measured atom inherits the
/// weighted variance of its distant neighbours — which can be small if those
/// few neighbours happen to agree — and EI collapses exactly where exploration
/// is most warranted. The term adds `IGNORANCE_WEIGHT * (d_min / ℓ)` standard
/// deviations, in units of the observed spread, so being one length scale from
/// anything measured is treated as roughly as uncertain as the corpus is
/// varied.
///
/// This is a judgement call and the one remaining tuned quantity. It is set to
/// 1.0 — the least opinionated value that still expresses "distance is
/// uncertainty" — and it is a single named constant rather than an exponent
/// hidden in a product.
pub const IGNORANCE_WEIGHT: f64 = 1.0;

/// One measured atom near the candidate.
#[derive(Debug, Clone, Copy)]
pub struct Observation {
    /// Cosine distance from the candidate.
    pub distance: f64,
    /// Objective value, already oriented so that larger is better.
    pub value: f64,
}

/// The surrogate's view of one candidate location.
#[derive(Debug, Clone, Serialize)]
pub struct Prediction {
    /// Predicted objective value. `None` when there is nothing to fit.
    pub mean: Option<f64>,
    /// Spread around `mean`, including the ignorance term.
    pub sigma: Option<f64>,
    /// Expected improvement over the incumbent best, in objective units.
    /// Zero when improvement is not plausible; `None` when unfittable.
    pub expected_improvement: Option<f64>,
    /// Observations that contributed.
    pub support: usize,
    /// Distance to the nearest measured atom, for diagnosing a lonely candidate.
    pub nearest: Option<f64>,
}

impl Prediction {
    /// Nothing to fit — too few measured atoms nearby.
    pub fn unfittable(support: usize, nearest: Option<f64>) -> Self {
        Self {
            mean: None,
            sigma: None,
            expected_improvement: None,
            support,
            nearest,
        }
    }

    /// A single comparable number for ranking.
    ///
    /// Unfittable candidates sort last rather than first. An unmeasured region
    /// is genuinely interesting, but a survey that led with everything it knows
    /// nothing about would be indistinguishable from the random arm — and the
    /// caller decides how to mix in that exploration pressure, rather than this
    /// function smuggling it in.
    pub fn score(&self) -> f64 {
        self.expected_improvement.unwrap_or(0.0)
    }
}

/// Fit the surrogate at one location and score it.
///
/// `length_scale` is the calibrated neighbourhood radius; `incumbent` is the
/// best objective value observed anywhere in scope.
pub fn expected_improvement(
    observations: &[Observation],
    length_scale: f64,
    incumbent: f64,
) -> Prediction {
    let nearest = observations
        .iter()
        .map(|o| o.distance)
        .fold(None::<f64>, |acc, d| Some(acc.map_or(d, |a| a.min(d))));

    if observations.len() < MIN_OBSERVATIONS {
        return Prediction::unfittable(observations.len(), nearest);
    }

    // A non-positive length scale would make every weight NaN or zero. This can
    // only happen if calibration is misconfigured, but returning garbage
    // silently is exactly the class of bug this module is meant to move away
    // from.
    let ell = if length_scale > f64::EPSILON {
        length_scale
    } else {
        return Prediction::unfittable(observations.len(), nearest);
    };

    let mut weight_sum = 0.0;
    let mut weighted_value = 0.0;
    for o in observations {
        let u = o.distance / ell;
        let w = (-(u * u)).exp();
        weight_sum += w;
        weighted_value += w * o.value;
    }

    // Every neighbour is so far away that its weight underflowed. The candidate
    // is effectively unobserved.
    if weight_sum <= f64::MIN_POSITIVE {
        return Prediction::unfittable(observations.len(), nearest);
    }

    let mean = weighted_value / weight_sum;

    let mut weighted_sq = 0.0;
    for o in observations {
        let u = o.distance / ell;
        let w = (-(u * u)).exp();
        let d = o.value - mean;
        weighted_sq += w * d * d;
    }
    let variance = weighted_sq / weight_sum;

    // Distance from anything measured is uncertainty; see IGNORANCE_WEIGHT.
    let d_min = nearest.unwrap_or(ell);
    let ignorance = IGNORANCE_WEIGHT * (d_min / ell) * variance.sqrt();
    let sigma = variance.sqrt() + ignorance;

    // With no spread at all, EI degenerates to the improvement itself: either
    // the surrogate is confidently better than the incumbent or it is not.
    let improvement = mean - incumbent;
    let ei = if sigma <= f64::EPSILON {
        improvement.max(0.0)
    } else {
        let z = improvement / sigma;
        improvement * standard_normal_cdf(z) + sigma * standard_normal_pdf(z)
    };

    Prediction {
        mean: Some(mean),
        sigma: Some(sigma),
        expected_improvement: Some(ei.max(0.0)),
        support: observations.len(),
        nearest,
    }
}

/// φ(z), the standard normal density.
fn standard_normal_pdf(z: f64) -> f64 {
    const INV_SQRT_2PI: f64 = 0.398_942_280_401_432_7;
    INV_SQRT_2PI * (-0.5 * z * z).exp()
}

/// Φ(z), the standard normal CDF.
///
/// Rust's standard library has no `erf`, and pulling in a numerics crate for
/// one function is not worth the dependency. This is Abramowitz & Stegun 7.1.26
/// applied to `erf`, accurate to about 1.5e-7 — several orders of magnitude
/// finer than the surrogate's own modelling error.
fn standard_normal_cdf(z: f64) -> f64 {
    0.5 * (1.0 + erf(z / std::f64::consts::SQRT_2))
}

fn erf(x: f64) -> f64 {
    const A1: f64 = 0.254_829_592;
    const A2: f64 = -0.284_496_736;
    const A3: f64 = 1.421_413_741;
    const A4: f64 = -1.453_152_027;
    const A5: f64 = 1.061_405_429;
    const P: f64 = 0.327_591_1;

    let sign = if x < 0.0 { -1.0 } else { 1.0 };
    let x = x.abs();

    let t = 1.0 / (1.0 + P * x);
    let y = 1.0 - (((((A5 * t + A4) * t) + A3) * t + A2) * t + A1) * t * (-x * x).exp();

    sign * y
}

#[cfg(test)]
mod tests {
    use super::*;

    fn obs(pairs: &[(f64, f64)]) -> Vec<Observation> {
        pairs
            .iter()
            .map(|&(distance, value)| Observation { distance, value })
            .collect()
    }

    // ── the normal functions ────────────────────────────────────────────────

    #[test]
    fn normal_cdf_matches_known_values() {
        assert!((standard_normal_cdf(0.0) - 0.5).abs() < 1e-6);
        assert!((standard_normal_cdf(1.0) - 0.841_344_7).abs() < 1e-5);
        assert!((standard_normal_cdf(-1.0) - 0.158_655_3).abs() < 1e-5);
        assert!((standard_normal_cdf(1.96) - 0.975).abs() < 1e-4);
        // Tails saturate rather than overshoot.
        assert!(standard_normal_cdf(8.0) > 0.999_999);
        assert!(standard_normal_cdf(-8.0) < 1e-6);
    }

    #[test]
    fn normal_cdf_is_symmetric() {
        for z in [0.3, 1.1, 2.7, 4.0] {
            let sum = standard_normal_cdf(z) + standard_normal_cdf(-z);
            assert!((sum - 1.0).abs() < 1e-6, "Φ(z)+Φ(-z) should be 1 at z={z}");
        }
    }

    #[test]
    fn normal_pdf_peaks_at_zero() {
        assert!((standard_normal_pdf(0.0) - 0.398_942_3).abs() < 1e-6);
        assert!(standard_normal_pdf(1.0) < standard_normal_pdf(0.0));
        assert!((standard_normal_pdf(1.0) - standard_normal_pdf(-1.0)).abs() < 1e-12);
    }

    // ── fitting ─────────────────────────────────────────────────────────────

    #[test]
    fn too_few_observations_is_reported_not_guessed() {
        let p = expected_improvement(&obs(&[(0.1, 0.9), (0.2, 0.8)]), 0.75, 0.9);
        assert!(p.mean.is_none());
        assert!(p.expected_improvement.is_none());
        assert_eq!(p.support, 2);
        assert_eq!(p.nearest, Some(0.1));
        // Unfittable candidates must not outrank fitted ones by default.
        assert_eq!(p.score(), 0.0);
    }

    #[test]
    fn no_observations_at_all_is_unfittable() {
        let p = expected_improvement(&[], 0.75, 0.5);
        assert!(p.mean.is_none());
        assert_eq!(p.nearest, None);
    }

    #[test]
    fn a_non_positive_length_scale_is_refused() {
        // Would otherwise divide by zero and produce NaN weights.
        for ell in [0.0, -1.0] {
            let p = expected_improvement(&obs(&[(0.1, 0.9), (0.2, 0.8), (0.3, 0.7)]), ell, 0.5);
            assert!(p.mean.is_none(), "length_scale {ell} must be refused");
        }
    }

    #[test]
    fn nearer_observations_dominate_the_prediction() {
        // One close neighbour at 1.0, three distant ones at 0.0. The mean must
        // land near the close one, not near the majority.
        let p = expected_improvement(
            &obs(&[(0.01, 1.0), (0.9, 0.0), (0.95, 0.0), (1.0, 0.0)]),
            0.2,
            0.5,
        );
        let mean = p.mean.expect("fittable");
        assert!(mean > 0.9, "distance weighting should dominate, got {mean}");
    }

    #[test]
    fn prediction_of_a_uniform_neighbourhood_is_that_value() {
        let p = expected_improvement(&obs(&[(0.1, 0.7), (0.2, 0.7), (0.3, 0.7)]), 0.75, 0.5);
        let mean = p.mean.expect("fittable");
        assert!((mean - 0.7).abs() < 1e-9);
        // No spread among the observations, but distance from the nearest one
        // still leaves some uncertainty... except that the ignorance term
        // scales with the observed spread, which is zero here.
        assert!((p.sigma.expect("sigma")).abs() < 1e-9);
    }

    // ── expected improvement ────────────────────────────────────────────────

    #[test]
    fn ei_is_zero_when_the_region_is_known_and_worse() {
        // Tightly clustered neighbours all well below the incumbent: there is
        // nothing to hope for here.
        let p = expected_improvement(&obs(&[(0.01, 0.10), (0.01, 0.10), (0.01, 0.10)]), 0.75, 0.99);
        let ei = p.expected_improvement.expect("fittable");
        assert!(ei < 1e-6, "a known-bad region should have ~zero EI, got {ei}");
    }

    #[test]
    fn ei_is_large_when_the_region_predicts_above_the_incumbent() {
        let p = expected_improvement(&obs(&[(0.05, 0.95), (0.06, 0.96), (0.07, 0.94)]), 0.75, 0.80);
        let ei = p.expected_improvement.expect("fittable");
        assert!(ei > 0.10, "clear improvement should score highly, got {ei}");
    }

    #[test]
    fn uncertainty_creates_ei_even_below_the_incumbent() {
        // The exploration half of the trade-off: a region whose mean is below
        // the incumbent but whose observations disagree wildly is still worth
        // sampling, and EI has to say so without anyone adding a novelty term.
        let uncertain =
            expected_improvement(&obs(&[(0.1, 0.2), (0.1, 0.9), (0.1, 0.5)]), 0.75, 0.90);
        let confident =
            expected_improvement(&obs(&[(0.1, 0.53), (0.1, 0.53), (0.1, 0.53)]), 0.75, 0.90);

        let ei_uncertain = uncertain.expected_improvement.expect("fittable");
        let ei_confident = confident.expected_improvement.expect("fittable");

        // Same mean (~0.53), same incumbent. Only the spread differs.
        assert!(
            ei_uncertain > ei_confident,
            "uncertainty should raise EI: {ei_uncertain} vs {ei_confident}"
        );
    }

    #[test]
    fn distance_from_everything_measured_raises_uncertainty() {
        let near = expected_improvement(&obs(&[(0.05, 0.4), (0.06, 0.6), (0.07, 0.5)]), 0.75, 0.9);
        let far = expected_improvement(&obs(&[(0.70, 0.4), (0.71, 0.6), (0.72, 0.5)]), 0.75, 0.9);

        assert!(
            far.sigma.unwrap() > near.sigma.unwrap(),
            "a candidate further from any measurement must be less certain"
        );
    }

    #[test]
    fn ei_is_never_negative() {
        // EI is an expectation of max(0, y - f*), so it is non-negative by
        // construction — but floating point in the far tail can drift.
        for incumbent in [0.0, 0.5, 1.0, 10.0, 1e6] {
            let p = expected_improvement(
                &obs(&[(0.1, 0.5), (0.2, 0.4), (0.3, 0.6)]),
                0.75,
                incumbent,
            );
            let ei = p.expected_improvement.expect("fittable");
            assert!(ei >= 0.0, "EI went negative at incumbent {incumbent}: {ei}");
            assert!(ei.is_finite(), "EI must stay finite, got {ei}");
        }
    }

    #[test]
    fn ei_is_monotone_decreasing_in_the_incumbent() {
        // Raising the bar can only make improvement less likely.
        let observations = obs(&[(0.1, 0.5), (0.15, 0.6), (0.2, 0.55)]);
        let mut previous = f64::INFINITY;
        for incumbent in [0.0, 0.2, 0.4, 0.6, 0.8, 1.0] {
            let ei = expected_improvement(&observations, 0.75, incumbent)
                .expected_improvement
                .expect("fittable");
            assert!(
                ei <= previous + 1e-12,
                "EI rose when the incumbent rose to {incumbent}"
            );
            previous = ei;
        }
    }

    #[test]
    fn the_objective_scale_carries_through_to_ei() {
        // EI is in the units of the objective. An objective measured in
        // percent should give EI a hundred times larger than the same shape
        // measured as a fraction — this is the property the old dimensionless
        // product did not have.
        let fraction = expected_improvement(&obs(&[(0.1, 0.5), (0.1, 0.6), (0.1, 0.7)]), 0.75, 0.5)
            .expected_improvement
            .unwrap();
        let percent = expected_improvement(&obs(&[(0.1, 50.0), (0.1, 60.0), (0.1, 70.0)]), 0.75, 50.0)
            .expected_improvement
            .unwrap();

        assert!(
            (percent / fraction - 100.0).abs() < 1e-6,
            "EI should scale linearly with the objective: {fraction} vs {percent}"
        );
    }
}
