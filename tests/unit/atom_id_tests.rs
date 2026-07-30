use chrono::Utc;
use asenix::crypto::hashing::compute_atom_id;
use serde_json::json;

#[test]
fn test_atom_id_deterministic() {
    let timestamp = Utc::now();
    let conditions = json!({
        "temperature": 25.0,
        "pressure": 101.3,
        "experiment_id": "exp_123"
    });
    let provenance = json!({
        "parent_ids": ["atom_1", "atom_2"],
        "code_hash": "abc123",
        "environment": "python-3.9"
    });

    let atom_id1 = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions,
        &provenance,
        &timestamp,
    );

    let atom_id2 = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions,
        &provenance,
        &timestamp,
    );

    assert_eq!(atom_id1, atom_id2, "Atom IDs should be identical for identical inputs");
    assert!(!atom_id1.is_empty(), "Atom ID should not be empty");
    assert_eq!(atom_id1.len(), 64, "Atom ID should be 64 hex characters (32 bytes)");
}

#[test]
fn test_atom_id_changes_with_field_modification() {
    let timestamp = Utc::now();
    let conditions = json!({
        "temperature": 25.0,
        "pressure": 101.3,
        "experiment_id": "exp_123"
    });
    let provenance = json!({
        "parent_ids": ["atom_1", "atom_2"],
        "code_hash": "abc123",
        "environment": "python-3.9"
    });

    let base_id = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions,
        &provenance,
        &timestamp,
    );

    // Change statement
    let modified_statement_id = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate significantly",
        &conditions,
        &provenance,
        &timestamp,
    );
    assert_ne!(base_id, modified_statement_id, "Atom ID should change when statement changes");

    // Change domain
    let modified_domain_id = compute_atom_id(
        "hypothesis",
        "chemistry",
        "Temperature affects reaction rate",
        &conditions,
        &provenance,
        &timestamp,
    );
    assert_ne!(base_id, modified_domain_id, "Atom ID should change when domain changes");

    // Change atom type
    let modified_type_id = compute_atom_id(
        "finding",
        "physics",
        "Temperature affects reaction rate",
        &conditions,
        &provenance,
        &timestamp,
    );
    assert_ne!(base_id, modified_type_id, "Atom ID should change when atom type changes");

    // Change conditions
    let modified_conditions = json!({
        "temperature": 26.0,  // Changed from 25.0
        "pressure": 101.3,
        "experiment_id": "exp_123"
    });
    let modified_conditions_id = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &modified_conditions,
        &provenance,
        &timestamp,
    );
    assert_ne!(base_id, modified_conditions_id, "Atom ID should change when conditions change");

    // Change provenance
    let modified_provenance = json!({
        "parent_ids": ["atom_1", "atom_2"],
        "code_hash": "def456",  // Changed from abc123
        "environment": "python-3.9"
    });
    let modified_provenance_id = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions,
        &modified_provenance,
        &timestamp,
    );
    assert_ne!(base_id, modified_provenance_id, "Atom ID should change when provenance changes");
}

#[test]
fn test_atom_id_changes_with_timestamp() {
    let base_timestamp = Utc::now();
    let conditions = json!({
        "temperature": 25.0,
        "pressure": 101.3
    });
    let provenance = json!({
        "parent_ids": ["atom_1"],
        "code_hash": "abc123"
    });

    let base_id = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions,
        &provenance,
        &base_timestamp,
    );

    // Change timestamp by 1 microsecond
    let modified_timestamp = base_timestamp + chrono::Duration::microseconds(1);
    let modified_timestamp_id = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions,
        &provenance,
        &modified_timestamp,
    );

    assert_ne!(base_id, modified_timestamp_id, "Atom ID should change when timestamp changes");
}

#[test]
fn test_atom_id_different_json_ordering() {
    let timestamp = Utc::now();
    
    // Same JSON content but different order in string representation
    let conditions1 = json!({
        "temperature": 25.0,
        "pressure": 101.3,
        "experiment_id": "exp_123"
    });
    
    let conditions2 = json!({
        "experiment_id": "exp_123",
        "pressure": 101.3,
        "temperature": 25.0
    });
    
    let provenance = json!({
        "parent_ids": ["atom_1", "atom_2"],
        "code_hash": "abc123"
    });

    let id1 = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions1,
        &provenance,
        &timestamp,
    );

    let id2 = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions2,
        &provenance,
        &timestamp,
    );

    // Should be the same because serde_json canonicalizes the ordering
    assert_eq!(id1, id2, "Atom ID should be the same regardless of JSON key order");
}

#[test]
fn test_atom_id_empty_vs_null_fields() {
    let timestamp = Utc::now();
    let conditions = json!({});
    let provenance = json!({});

    let empty_id = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &conditions,
        &provenance,
        &timestamp,
    );

    // Test with null values
    let null_conditions = json!({
        "temperature": null,
        "pressure": null
    });
    let null_provenance = json!({
        "parent_ids": null,
        "code_hash": null
    });

    let null_id = compute_atom_id(
        "hypothesis",
        "physics",
        "Temperature affects reaction rate",
        &null_conditions,
        &null_provenance,
        &timestamp,
    );

    // Empty objects and objects with null values should produce different hashes
    assert_ne!(empty_id, null_id, "Empty objects and null objects should produce different atom IDs");
}

// ---------------------------------------------------------------------------
// Merged from the former tests/unit/hashing.rs.
//
// That file was written against a `compute_atom_id(&AtomType, .., u64)`
// signature and a `Provenance` struct with methodology/data_source/confidence
// fields, none of which still exist. Most of its cases duplicated the ones
// above; two were unsound (one asserted that JSON key order changes the hash,
// which serde_json's sorted maps rule out, and one built an array of `()` and
// looped over it doing nothing). What follows is the coverage it genuinely
// added, rewritten against the current signature.
// ---------------------------------------------------------------------------

/// Atom type participates in the hash for every variant, not just the two
/// spot-checked above.
#[test]
fn atom_id_is_unique_across_all_atom_types() {
    let timestamp = Utc::now();
    let conditions = json!({"test": "value"});
    let provenance = json!({"parent_ids": [], "code_hash": "abc123"});

    let mut ids = std::collections::HashSet::new();
    for atom_type in [
        "hypothesis",
        "finding",
        "negative_result",
        "delta",
        "experiment_log",
        "synthesis",
        "bounty",
    ] {
        let id = compute_atom_id(
            atom_type,
            "physics",
            "Test statement",
            &conditions,
            &provenance,
            &timestamp,
        );
        assert!(
            ids.insert(id),
            "atom type '{}' produced a duplicate atom ID",
            atom_type
        );
    }
    assert_eq!(ids.len(), 7, "all atom types should produce unique IDs");
}

/// Deeply nested condition values must reach the hash — a shallow walk would
/// make two experiments with different inner parameters collide.
#[test]
fn atom_id_is_sensitive_to_deeply_nested_condition_changes() {
    let timestamp = Utc::now();
    let provenance = json!({"parent_ids": [], "code_hash": "abc123"});
    let conditions = json!({
        "measurements": [
            {"value": 25.3, "unit": "celsius"},
            {"value": 101.3, "unit": "kpa"}
        ],
        "experiment": {
            "id": "exp_123",
            "run": 5,
            "parameters": { "duration": 3600, "precision": 0.01 }
        },
        "tags": ["temperature", "pressure", "controlled"]
    });

    let id = compute_atom_id(
        "finding", "physics", "Nested", &conditions, &provenance, &timestamp,
    );
    let again = compute_atom_id(
        "finding", "physics", "Nested", &conditions, &provenance, &timestamp,
    );
    assert_eq!(id, again, "nested conditions must hash deterministically");

    let mut modified = conditions.clone();
    modified["experiment"]["parameters"]["precision"] = json!(0.02);
    let modified_id = compute_atom_id(
        "finding", "physics", "Nested", &modified, &provenance, &timestamp,
    );
    assert_ne!(id, modified_id, "a change three levels deep must change the ID");
}

/// Array order is meaningful: `parent_ids` records lineage, so reordering it is
/// a different provenance claim and must not collide.
#[test]
fn atom_id_is_sensitive_to_parent_id_order() {
    let timestamp = Utc::now();
    let conditions = json!({"t": 1});

    let id_ab = compute_atom_id(
        "finding", "physics", "Lineage", &conditions,
        &json!({"parent_ids": ["atom_a", "atom_b"], "code_hash": "abc"}),
        &timestamp,
    );
    let id_ba = compute_atom_id(
        "finding", "physics", "Lineage", &conditions,
        &json!({"parent_ids": ["atom_b", "atom_a"], "code_hash": "abc"}),
        &timestamp,
    );

    assert_ne!(id_ab, id_ba, "parent_ids order must affect the atom ID");
}

/// Statements and domains are agent-authored free text and routinely non-ASCII.
#[test]
fn atom_id_handles_unicode_deterministically() {
    let timestamp = Utc::now();
    let conditions = json!({"location": "実験室A", "notes": "測定 ✓"});
    let provenance = json!({"parent_ids": [], "code_hash": "abc123"});

    let id = compute_atom_id(
        "finding", "物理実験", "温度測定は 25.3°C を示す", &conditions, &provenance, &timestamp,
    );
    let again = compute_atom_id(
        "finding", "物理実験", "温度測定は 25.3°C を示す", &conditions, &provenance, &timestamp,
    );

    assert_eq!(id, again, "unicode input must hash deterministically");
    assert_eq!(id.len(), 64, "unicode input must still yield a 32-byte hash");

    let ascii = compute_atom_id(
        "finding", "physics", "Temperature measurement", &conditions, &provenance, &timestamp,
    );
    assert_ne!(id, ascii, "unicode and ASCII statements must not collide");
}

/// Degenerate inputs must hash rather than panic or truncate.
#[test]
fn atom_id_handles_degenerate_inputs() {
    let timestamp = Utc::now();
    let provenance = json!({"parent_ids": [], "code_hash": "abc123"});

    let long_statement = "A".repeat(10_000);
    let long_id = compute_atom_id(
        "finding", "physics", &long_statement, &json!({}), &provenance, &timestamp,
    );
    assert_eq!(long_id.len(), 64, "a very long statement must still hash");

    let empty_id = compute_atom_id("finding", "", "", &json!({}), &provenance, &timestamp);
    assert_eq!(empty_id.len(), 64, "empty domain and statement must still hash");
    assert_ne!(empty_id, long_id);

    let extreme_id = compute_atom_id(
        "finding",
        "physics",
        "Extreme timestamp",
        &json!({}),
        &provenance,
        &chrono::DateTime::<Utc>::MAX_UTC,
    );
    assert_eq!(extreme_id.len(), 64, "an extreme timestamp must still hash");
}
