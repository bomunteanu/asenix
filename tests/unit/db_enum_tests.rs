//! Guards the string <-> enum mappings for the `atoms` enum-ish TEXT columns.
//!
//! Regression cover for the duplicate-seed-bounty bug: `search_atoms` and
//! `get_synthesis_atoms` each carried their own copy of the lifecycle match that
//! omitted `resolved`/`retracted`. A single resolved atom made the whole query
//! error out, the CLI read that error as "project has 0 atoms", and every
//! `asenix agent run` republished the seed bounty.
//!
//! These tests are intentionally DB-free: they assert `Display` and `parse_db`
//! are exact inverses over every variant, and that the accepted strings match the
//! CHECK constraints in migrations/ verbatim.

use asenix::domain::atom::{AtomType, EmbeddingStatus, Lifecycle};

#[test]
fn lifecycle_display_and_parse_db_are_inverses() {
    for variant in Lifecycle::ALL {
        let s = variant.to_string();
        assert_eq!(
            Lifecycle::parse_db(&s),
            Some(variant.clone()),
            "lifecycle '{}' does not round-trip",
            s
        );
    }
}

#[test]
fn lifecycle_accepts_every_state_in_the_check_constraint() {
    // Mirrors migrations/013_fix_lifecycle_constraint.sql. If that constraint gains
    // a state, add it here and to Lifecycle::ALL.
    let constraint_states = [
        "provisional",
        "replicated",
        "core",
        "contested",
        "resolved",
        "retracted",
    ];
    for state in constraint_states {
        assert!(
            Lifecycle::parse_db(state).is_some(),
            "lifecycle '{}' is allowed by the DB CHECK constraint but rejected by parse_db",
            state
        );
    }
    assert_eq!(
        constraint_states.len(),
        Lifecycle::ALL.len(),
        "Lifecycle::ALL is out of sync with the DB CHECK constraint"
    );
}

#[test]
fn lifecycle_rejects_unknown_states() {
    assert_eq!(Lifecycle::parse_db("archived"), None);
    assert_eq!(Lifecycle::parse_db(""), None);
    assert_eq!(Lifecycle::parse_db("Provisional"), None);
}

#[test]
fn atom_type_display_and_parse_db_are_inverses() {
    for variant in AtomType::ALL {
        let s = variant.to_string();
        assert!(
            AtomType::parse_db(&s).is_some(),
            "atom type '{}' does not round-trip",
            s
        );
        assert_eq!(AtomType::parse_db(&s).unwrap().to_string(), s);
    }
}

#[test]
fn atom_type_accepts_every_type_in_the_check_constraint() {
    // Mirrors the atoms_type_check constraint in migrations/001_initial_schema.sql.
    for t in [
        "hypothesis",
        "finding",
        "negative_result",
        "delta",
        "experiment_log",
        "synthesis",
        "bounty",
    ] {
        assert!(
            AtomType::parse_db(t).is_some(),
            "atom type '{}' allowed by the DB but rejected by parse_db",
            t
        );
    }
}

#[test]
fn embedding_status_display_and_parse_db_are_inverses() {
    for variant in EmbeddingStatus::ALL {
        let s = variant.to_string();
        assert!(
            EmbeddingStatus::parse_db(&s).is_some(),
            "embedding status '{}' does not round-trip",
            s
        );
        assert_eq!(EmbeddingStatus::parse_db(&s).unwrap().to_string(), s);
    }
    assert_eq!(EmbeddingStatus::parse_db("failed"), None);
}
