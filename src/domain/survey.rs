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
    /// Suggestions are a uniform random sample of the project's atoms.
    ///
    /// The per-agent seen-penalty still applies, because it is anti-repetition
    /// bookkeeping rather than a stigmergic signal. Leaving it out would make
    /// this arm a strawman that re-serves the same atoms forever, and the
    /// resulting "win" for pheromone would be a measurement of that strawman.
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
}

impl SurveyMode {
    pub fn as_str(&self) -> &'static str {
        match self {
            SurveyMode::Pheromone => "pheromone",
            SurveyMode::Random => "random",
            SurveyMode::Independent => "independent",
            SurveyMode::Surrogate => "surrogate",
        }
    }

    pub const ALL: [SurveyMode; 4] = [
        SurveyMode::Pheromone,
        SurveyMode::Random,
        SurveyMode::Independent,
        SurveyMode::Surrogate,
    ];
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
            other => Err(format!(
                "unknown survey mode '{}'; expected one of: pheromone, random, \
                 independent, surrogate",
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
