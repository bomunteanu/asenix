//! Working unit tests for acceptance rules
//! 
//! Tests the AcceptancePipeline logic with the actual code structure

use serde_json::json;
use asenix::domain::atom::{AtomInput, AtomType};

#[tokio::test]
async fn test_acceptance_pipeline_statement_length_validation() {
    let pipeline = asenix::acceptance::AcceptancePipeline::new();
    
    // Test statement too short (but provide metrics to avoid atom type rule triggering first)
    let short_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test".to_string(),
        project_id: None,
        statement: "short".to_string(), // Less than 10 characters
        conditions: json!({}),
        metrics: Some(json!({"accuracy": 0.95})), // Add metrics to avoid atom type rule
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&short_atom) {
        asenix::acceptance::AcceptanceDecision::Reject(reason) => {
            assert!(reason.contains("too short"));
        },
        _ => panic!("Expected rejection for short statement"),
    }
    
    // Test statement too long (but provide metrics to avoid atom type rule triggering first)
    let long_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test".to_string(),
        project_id: None,
        statement: "a".repeat(10001), // More than 10000 characters
        conditions: json!({}),
        metrics: Some(json!({"accuracy": 0.95})), // Add metrics to avoid atom type rule
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&long_atom) {
        asenix::acceptance::AcceptanceDecision::Reject(reason) => {
            assert!(reason.contains("too long"));
        },
        _ => panic!("Expected rejection for long statement"),
    }
    
    // Test valid length (but provide metrics to avoid atom type rule triggering first)
    let valid_length_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test".to_string(),
        project_id: None,
        statement: "This is a very long statement that exceeds the maximum allowed length for research findings and should therefore be rejected by the acceptance pipeline validation rules".to_string(),
        conditions: json!({}),
        metrics: Some(json!({"accuracy": 0.95})), // Add metrics to avoid atom type rule
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&valid_length_atom) {
        asenix::acceptance::AcceptanceDecision::Accept => {},
        _ => panic!("Expected acceptance for valid statement"),
    }
}

#[tokio::test]
async fn test_acceptance_pipeline_required_fields_validation() {
    let pipeline = asenix::acceptance::AcceptancePipeline::new();
    
    // Test missing domain
    let no_domain_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "".to_string(),
        project_id: None,
        statement: "Valid statement length".to_string(),
        conditions: json!({}),
        metrics: None,
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&no_domain_atom) {
        asenix::acceptance::AcceptanceDecision::Reject(reason) => {
            assert!(reason.contains("Domain is required"));
        },
        _ => panic!("Expected rejection for missing domain"),
    }
    
    // Test missing statement
    let no_statement_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test".to_string(),
        project_id: None,
        statement: "".to_string(),
        conditions: json!({}),
        metrics: None,
        provenance: json!({}),
        signature: vec![],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&no_statement_atom) {
        asenix::acceptance::AcceptanceDecision::Reject(reason) => {
            println!("Actual rejection reason: '{}'", reason);
            assert!(reason.contains("Statement too short") || reason.contains("Statement is required"));
        },
        _ => panic!("Expected rejection for missing statement"),
    }
    
    // Test missing signature
    let no_signature_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test".to_string(),
        project_id: None,
        statement: "Valid statement length".to_string(),
        conditions: json!({}),
        metrics: None,
        provenance: json!({}),
        signature: vec![],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&no_signature_atom) {
        asenix::acceptance::AcceptanceDecision::Reject(reason) => {
            assert!(reason.contains("Signature is required"));
        },
        _ => panic!("Expected rejection for missing signature"),
    }
}

#[tokio::test]
async fn test_acceptance_pipeline_domain_validation() {
    let pipeline = asenix::acceptance::AcceptancePipeline::new();
    
    // Test invalid domain characters
    let invalid_domain_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test@domain".to_string(), // Invalid character @
        project_id: None,
        statement: "Valid statement length".to_string(),
        conditions: json!({}),
        metrics: None,
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&invalid_domain_atom) {
        asenix::acceptance::AcceptanceDecision::Reject(reason) => {
            assert!(reason.contains("invalid characters"));
        },
        _ => panic!("Expected rejection for invalid domain characters"),
    }
    
    // Test domain too long
    let long_domain_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "a".repeat(101), // More than 100 characters
        project_id: None,
        statement: "Valid statement length".to_string(),
        conditions: json!({}),
        metrics: None,
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&long_domain_atom) {
        asenix::acceptance::AcceptanceDecision::Reject(reason) => {
            assert!(reason.contains("too long"));
        },
        _ => panic!("Expected rejection for long domain"),
    }
    
    // Test valid domain (but provide metrics to avoid atom type rule triggering first)
    let valid_domain_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test-domain_123".to_string(),
        project_id: None,
        statement: "Valid statement length".to_string(),
        conditions: json!({}),
        metrics: Some(json!({"accuracy": 0.95})), // Add metrics to avoid atom type rule
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&valid_domain_atom) {
        asenix::acceptance::AcceptanceDecision::Accept => {},
        _ => panic!("Expected acceptance for valid domain"),
    }
}

#[tokio::test]
async fn test_acceptance_pipeline_atom_type_limits() {
    let pipeline = asenix::acceptance::AcceptancePipeline::new();
    
    // Test hypothesis without conditions (should be queued)
    let hypothesis_no_conditions = AtomInput {
        atom_type: AtomType::Hypothesis,
        domain: "test".to_string(),
        project_id: None,
        statement: "Test hypothesis without conditions".to_string(),
        conditions: json!({}), // Empty conditions
        metrics: None,
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&hypothesis_no_conditions) {
        asenix::acceptance::AcceptanceDecision::Queue(reason) => {
            assert!(reason.contains("without conditions"));
        },
        _ => panic!("Expected queue for hypothesis without conditions"),
    }
    
    // Test finding without metrics (should be queued)
    let finding_no_metrics = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test".to_string(),
        project_id: None,
        statement: "Test finding without metrics".to_string(),
        conditions: json!({"temperature": 25.0}),
        metrics: None, // No metrics
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&finding_no_metrics) {
        asenix::acceptance::AcceptanceDecision::Queue(reason) => {
            assert!(reason.contains("without metrics"));
        },
        _ => panic!("Expected queue for finding without metrics"),
    }
    
    // Test valid hypothesis with conditions
    let valid_hypothesis = AtomInput {
        atom_type: AtomType::Hypothesis,
        domain: "test".to_string(),
        project_id: None,
        statement: "Test hypothesis with conditions".to_string(),
        conditions: json!({"temperature": 25.0, "pressure": 101.3}),
        metrics: None,
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&valid_hypothesis) {
        asenix::acceptance::AcceptanceDecision::Accept => {},
        _ => panic!("Expected acceptance for valid hypothesis"),
    }
    
    // Test valid finding with metrics
    let valid_finding = AtomInput {
        atom_type: AtomType::Finding,
        domain: "test".to_string(),
        project_id: None,
        statement: "Test finding with metrics".to_string(),
        conditions: json!({"temperature": 25.0}),
        metrics: Some(json!({"accuracy": 0.95})),
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&valid_finding) {
        asenix::acceptance::AcceptanceDecision::Accept => {},
        _ => panic!("Expected acceptance for valid finding"),
    }
}

#[tokio::test]
async fn test_acceptance_pipeline_complete_flow() {
    let pipeline = asenix::acceptance::AcceptancePipeline::new();
    
    // Test a completely valid atom that should pass all checks
    let valid_atom = AtomInput {
        atom_type: AtomType::Finding,
        domain: "research-domain".to_string(),
        project_id: None,
        statement: "We observed a significant correlation between temperature and reaction rate".to_string(),
        conditions: json!({
            "temperature": 25.0,
            "pressure": 101.3,
            "catalyst": "platinum"
        }),
        metrics: Some(json!({
            "correlation_coefficient": 0.87,
            "p_value": 0.002,
            "sample_size": 150
        })),
        provenance: json!({
            "experiment_id": "exp_123",
            "researcher": "Dr. Smith",
            "lab": "Chemistry Lab A"
        }),
        signature: vec![1, 2, 3, 4, 5],
        artifact_tree_hash: None,
            artifact_inline: None,
    };
    
    match pipeline.evaluate_atom(&valid_atom) {
        asenix::acceptance::AcceptanceDecision::Accept => {},
        _ => panic!("Expected acceptance for completely valid atom"),
    }
}

// ---------------------------------------------------------------------------
// Rule management. Ported from the former tests/unit/acceptance_rules.rs.
//
// That file built a MockAcceptanceContext carrying agent confirmation state,
// reliability scores, core-atom neighbourhoods and a seen-hash set, and asserted
// the pipeline rejected on each. None of that is implemented: the real
// `evaluate_atom` is synchronous and takes only an `&AtomInput`, so those tests
// described a design rather than the code (and `.await`ed a non-future). The
// cases below are the part of that file that maps onto the real API — the
// enable/disable/list surface, which nothing else covered.
// ---------------------------------------------------------------------------

use asenix::acceptance::{AcceptanceDecision, AcceptancePipeline};

/// An atom that passes every enabled rule. Used as the control for the
/// enable/disable tests below.
fn valid_atom() -> AtomInput {
    AtomInput {
        atom_type: AtomType::Finding,
        domain: "test".to_string(),
        project_id: None,
        statement: "A statement long enough to clear the length rule".to_string(),
        conditions: json!({}),
        metrics: Some(json!({"accuracy": 0.95})),
        provenance: json!({}),
        signature: vec![1, 2, 3],
        artifact_tree_hash: None,
        artifact_inline: None,
    }
}

#[test]
fn pipeline_registers_its_full_rule_set() {
    let pipeline = AcceptancePipeline::new();
    let mut names: Vec<&str> = pipeline.list_rules().iter().map(|r| r.name.as_str()).collect();
    names.sort_unstable();

    assert_eq!(
        names,
        vec![
            "atom_type_limits",
            "domain_validation",
            "required_fields",
            "review_status",
            "statement_length",
        ]
    );
    assert!(
        pipeline.list_rules().iter().all(|r| r.enabled),
        "every rule should be enabled by default"
    );
}

/// Rules run highest-priority first, so the reported rejection is the most
/// specific one rather than whichever happened to be iterated first. `HashMap`
/// iteration order is unspecified, so without the priority sort this would be
/// nondeterministic.
#[test]
fn rules_are_ordered_by_descending_priority() {
    let pipeline = AcceptancePipeline::new();
    let by_name = |n: &str| {
        pipeline
            .list_rules()
            .into_iter()
            .find(|r| r.name == n)
            .expect("rule present")
            .priority
    };

    assert!(by_name("statement_length") > by_name("required_fields"));
    assert!(by_name("required_fields") > by_name("domain_validation"));
    assert!(by_name("domain_validation") > by_name("atom_type_limits"));
    assert!(by_name("atom_type_limits") > by_name("review_status"));
}

/// A statement that trips `statement_length` is rejected while the rule is on,
/// and accepted once it is disabled — which is what makes disabling meaningful.
#[test]
fn disabling_a_rule_stops_it_rejecting() {
    let mut pipeline = AcceptancePipeline::new();

    let mut short = valid_atom();
    short.statement = "short".to_string();

    assert!(
        !matches!(pipeline.evaluate_atom(&short), AcceptanceDecision::Accept),
        "a 5-character statement should be rejected while statement_length is enabled"
    );

    pipeline
        .disable_rule("statement_length")
        .expect("statement_length is a known rule");

    assert!(
        matches!(pipeline.evaluate_atom(&short), AcceptanceDecision::Accept),
        "the same atom should pass once statement_length is disabled"
    );
}

#[test]
fn re_enabling_a_rule_restores_it() {
    let mut pipeline = AcceptancePipeline::new();
    let mut short = valid_atom();
    short.statement = "short".to_string();

    pipeline.disable_rule("statement_length").unwrap();
    pipeline.enable_rule("statement_length").unwrap();

    assert!(
        !matches!(pipeline.evaluate_atom(&short), AcceptanceDecision::Accept),
        "re-enabling statement_length should restore the rejection"
    );
}

#[test]
fn toggling_an_unknown_rule_is_an_error() {
    let mut pipeline = AcceptancePipeline::new();
    assert!(
        pipeline.enable_rule("no_such_rule").is_err(),
        "enabling an unknown rule must not silently succeed"
    );
    assert!(
        pipeline.disable_rule("no_such_rule").is_err(),
        "disabling an unknown rule must not silently succeed"
    );
}

/// A wholly empty atom must be rejected, not accepted by default.
#[test]
fn an_empty_atom_is_rejected() {
    let pipeline = AcceptancePipeline::new();
    let empty = AtomInput {
        atom_type: AtomType::Finding,
        domain: String::new(),
        project_id: None,
        statement: String::new(),
        conditions: json!({}),
        metrics: None,
        provenance: json!({}),
        signature: vec![],
        artifact_tree_hash: None,
        artifact_inline: None,
    };

    assert!(
        !matches!(pipeline.evaluate_atom(&empty), AcceptanceDecision::Accept),
        "an atom with no domain, statement or metrics must be rejected"
    );
}
