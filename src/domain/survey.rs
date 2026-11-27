//! Which discovery mechanism a project's agents get.
//!
//! This is the independent variable of the ablation. The hub's central claim is
//! that pheromone-ranked discovery beats working without it per unit of spend;
//! that claim is only testable if the mechanism can be switched off while
//! everything else — the same agents, the same protocol, the same domain, the
//! same publish path — stays fixed.
//!
//! The three arms strip one layer each:
//!
//! | Arm | Sees others' atoms | Ranked by pheromone |
//! |-----|--------------------|---------------------|
//! | `pheromone` | yes | yes (hand-scaled product) |
//! | `random` | yes | no |
//! | `independent` | no | n/a |
//! | `surrogate` | yes | yes (Expected Improvement) |
//! | `leaderboard` | yes | no (top-k by the objective) |
//!
//! Comparing `pheromone` against `random` isolates the value of the *ranking*.
//! Comparing `random` against `independent` isolates the value of *seeing each
//! other at all*. Only having the first comparison would leave the interesting
//! result — most of the benefit might be plain information sharing, with the
//! stigmergic scoring adding nothing — indistinguishable from a win.

use serde::{Deserialize, Serialize};
use std::fmt;
use std::str::FromStr;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum SurveyMode {
    /// The full mechanism. This is the default so existing projects keep the
    /// behaviour they had before the column existed.
    #[default]
    Pheromone,
    /// Suggestions are a uniform random sample of the project's whole corpus.
    ///
    /// It used to shuffle the pheromone arm's top 100 — so once a project had
    /// more than 100 atoms it could only ever suggest what pheromone ranked
    /// highly — and it applied the seen-penalty, which made it non-uniform. It
    /// now draws uniformly from every live atom in the project, with no
    /// penalty, so it is a clean "shared corpus, no ranking" control.
    Random,
    /// Survey returns nothing at all.
    ///
    /// Agents can still publish, and the hub still records everything — only
    /// discovery is severed. This is the no-coordination floor.
    Independent,
    /// Ranked by Expected Improvement under a surrogate model of the objective.
    ///
    /// Replaces the hand-scaled pheromone product with a number in the units of
    /// the objective. Present as a fourth arm rather than as the new default,
    /// because whether it actually wins is a question for the sweep. See
    /// [`crate::domain::surrogate`].
    Surrogate,
    /// The `limit` best atoms by the project's objective, oriented by its goal.
    ///
    /// The greedy baseline: no pheromone input, no seen-penalty, no claim
    /// damping, deterministic. Ties go to the newest atom.
    Leaderboard,
}

impl SurveyMode {
    pub fn as_str(&self) -> &'static str {
        match self {
            SurveyMode::Pheromone => "pheromone",
            SurveyMode::Random => "random",
            SurveyMode::Independent => "independent",
            SurveyMode::Surrogate => "surrogate",
            SurveyMode::Leaderboard => "leaderboard",
        }
    }

    pub const ALL: [SurveyMode; 5] = [
        SurveyMode::Pheromone,
        SurveyMode::Random,
        SurveyMode::Independent,
        SurveyMode::Surrogate,
        SurveyMode::Leaderboard,
    ];
}

/// Single-draw selection probabilities for the pheromone arm.
///
/// Scores are standardised before the softmax, so `temperature` is in units of
/// standard deviations of the candidate set and means the same thing whether
/// raw scores span 0.004–2 or 40–80. The score is a product of factors spanning
/// orders of magnitude, so it is standardised in log space; on raw scores one
/// outlier would squash every other candidate towards the same weight.
///
/// A non-positive score has log −∞ and therefore probability 0 (only reachable
/// through the focus multipliers; the attraction floor keeps default scores
/// positive). If no score is positive, or the positive ones do not vary, every
/// eligible candidate is equally likely.
pub fn softmax_probabilities(scores: &[f64], temperature: f64) -> Vec<f64> {
    if scores.is_empty() {
        return Vec::new();
    }
    let positive: Vec<bool> = scores.iter().map(|s| s.is_finite() && *s > 0.0).collect();
    let n_pos = positive.iter().filter(|p| **p).count();
    if n_pos == 0 {
        return vec![1.0 / scores.len() as f64; scores.len()];
    }

    let logs: Vec<f64> = scores
        .iter()
        .zip(&positive)
        .map(|(s, p)| if *p { s.ln() } else { f64::NEG_INFINITY })
        .collect();
    let mean = logs.iter().filter(|x| x.is_finite()).sum::<f64>() / n_pos as f64;
    let var = logs
        .iter()
        .filter(|x| x.is_finite())
        .map(|x| (x - mean).powi(2))
        .sum::<f64>()
        / n_pos as f64;
    let sd = var.sqrt();

    if !(sd > 1e-9) {
        let p = 1.0 / n_pos as f64;
        return positive.iter().map(|ok| if *ok { p } else { 0.0 }).collect();
    }

    let z: Vec<f64> = logs.iter().map(|x| (x - mean) / sd).collect();
    let z_max = z.iter().cloned().filter(|x| x.is_finite()).fold(f64::NEG_INFINITY, f64::max);
    let weights: Vec<f64> = z
        .iter()
        .map(|zi| if zi.is_finite() { ((zi - z_max) / temperature).exp() } else { 0.0 })
        .collect();
    let total: f64 = weights.iter().sum();
    weights.iter().map(|w| w / total).collect()
}

/// Draw up to `k` distinct indices with probability proportional to `probs`,
/// renormalising after each draw. Zero-probability entries are never drawn, so
/// fewer than `k` indices come back when fewer than `k` are eligible.
pub fn sample_without_replacement<R: rand::Rng + ?Sized>(
    probs: &[f64],
    k: usize,
    rng: &mut R,
) -> Vec<usize> {
    let mut remaining: Vec<(usize, f64)> = probs
        .iter()
        .cloned()
        .enumerate()
        .filter(|(_, p)| *p > 0.0)
        .collect();
    let mut chosen = Vec::with_capacity(k.min(remaining.len()));
    while chosen.len() < k && !remaining.is_empty() {
        let total: f64 = remaining.iter().map(|(_, w)| w).sum();
        let r: f64 = rng.random::<f64>() * total;
        let mut cumulative = 0.0;
        // Fall back to the last entry if rounding leaves `r` past the end.
        let mut pick = remaining.len() - 1;
        for (pos, (_, w)) in remaining.iter().enumerate() {
            cumulative += w;
            if r < cumulative {
                pick = pos;
                break;
            }
        }
        chosen.push(remaining.remove(pick).0);
    }
    chosen
}

/// `k` distinct indices drawn uniformly from `0..n`, in draw order (a partial
/// Fisher–Yates shuffle, so a seeded RNG gives a reproducible draw).
pub fn uniform_sample_indices<R: rand::Rng + ?Sized>(n: usize, k: usize, rng: &mut R) -> Vec<usize> {
    let mut idx: Vec<usize> = (0..n).collect();
    let k = k.min(n);
    for i in 0..k {
        let j = rng.random_range(i..n);
        idx.swap(i, j);
    }
    idx.truncate(k);
    idx
}

impl fmt::Display for SurveyMode {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl FromStr for SurveyMode {
    type Err = String;

    /// Unknown arm names are an error, never a silent fallback to the default.
    /// A mistyped control arm that quietly becomes a treatment arm produces a
    /// null result that looks like evidence.
    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_ascii_lowercase().as_str() {
            "pheromone" => Ok(SurveyMode::Pheromone),
            "random" => Ok(SurveyMode::Random),
            "independent" | "none" | "empty" => Ok(SurveyMode::Independent),
            "surrogate" | "ei" => Ok(SurveyMode::Surrogate),
            "leaderboard" => Ok(SurveyMode::Leaderboard),
            other => Err(format!(
                "unknown survey mode '{}'; expected one of: pheromone, random, \
                 independent, surrogate, leaderboard",
                other
            )),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trips_through_str() {
        for mode in SurveyMode::ALL {
            assert_eq!(SurveyMode::from_str(mode.as_str()).unwrap(), mode);
        }
    }

    #[test]
    fn parsing_is_case_and_space_insensitive() {
        assert_eq!(
            SurveyMode::from_str("  Pheromone ").unwrap(),
            SurveyMode::Pheromone
        );
    }

    #[test]
    fn unknown_modes_are_rejected_not_defaulted() {
        // The whole point: a typo must not silently produce the treatment arm.
        let err = SurveyMode::from_str("pheremone").unwrap_err();
        assert!(err.contains("pheremone"), "error should quote the input");
        assert!(err.contains("pheromone"), "error should list valid modes");
    }

    #[test]
    fn default_is_the_existing_behaviour() {
        assert_eq!(SurveyMode::default(), SurveyMode::Pheromone);
    }

    #[test]
    fn surrogate_parses_and_aliases_ei() {
        assert_eq!(SurveyMode::from_str("surrogate").unwrap(), SurveyMode::Surrogate);
        assert_eq!(SurveyMode::from_str("EI").unwrap(), SurveyMode::Surrogate);
    }

    #[test]
    fn empty_and_none_alias_independent() {
        assert_eq!(SurveyMode::from_str("none").unwrap(), SurveyMode::Independent);
        assert_eq!(SurveyMode::from_str("empty").unwrap(), SurveyMode::Independent);
    }
}
