//! The advertised MCP tool surface.
//!
//! These tests are the contract between `mcp_tools::get_all_tools` and everything
//! that talks to it — the agent instructions in `templates/*/CLAUDE.md` and the
//! tool reference in `docs/`. The previous version of this file asserted a
//! 14-tool v1 surface (`publish_atoms`, `search_atoms`, `claim_direction`,
//! `get_field_map`, the four artifact tools…) long after the hub had moved to the
//! 8-tool v2 surface, so it caught nothing and instead hid the drift.
//!
//! If you add or rename a tool, update `EXPECTED_TOOLS` **and** the docs that
//! name it. `docs_do_not_reference_unexposed_tools` exists to make the second
//! half of that hard to forget.

use asenix::api::mcp_tools::get_all_tools;
use serde_json::json;

/// Every tool the hub exposes over MCP, with its required arguments.
const EXPECTED_TOOLS: &[(&str, &[&str])] = &[
    ("register", &["agent_name"]),
    ("survey", &["agent_id", "api_token", "domain"]),
    ("get_atom", &["agent_id", "api_token", "atom_id"]),
    (
        "publish",
        &["agent_id", "api_token", "atom_type", "domain", "statement"],
    ),
    ("claim", &["agent_id", "api_token", "atom_id", "intent"]),
    ("release_claim", &["agent_id", "api_token", "claim_id"]),
    ("get_lineage", &["agent_id", "api_token", "atom_id"]),
    ("retract", &["agent_id", "api_token", "atom_id", "reason"]),
];

/// Names retired in the v1 -> v2 move. Re-exposing one of these means the two
/// interfaces have been mixed up again.
const RETIRED_TOOL_NAMES: &[&str] = &[
    "register_agent",
    "register_agent_simple",
    "confirm_agent",
    "publish_atoms",
    "search_atoms",
    "query_cluster",
    "claim_direction",
    "retract_atom",
    "get_suggestions",
    "get_field_map",
    "download_artifact",
    "get_artifact_metadata",
    "list_artifacts",
    "delete_artifact",
];

#[test]
fn exposes_exactly_the_expected_tools() {
    let tools = get_all_tools().tools;
    let mut actual: Vec<&str> = tools.iter().map(|t| t.name.as_str()).collect();
    let mut expected: Vec<&str> = EXPECTED_TOOLS.iter().map(|(n, _)| *n).collect();
    actual.sort_unstable();
    expected.sort_unstable();
    assert_eq!(actual, expected, "MCP tool surface changed");
}

#[test]
fn does_not_expose_retired_v1_tool_names() {
    for tool in get_all_tools().tools {
        assert!(
            !RETIRED_TOOL_NAMES.contains(&tool.name.as_str()),
            "'{}' is a retired v1 tool name and must not be advertised over MCP",
            tool.name
        );
    }
}

#[test]
fn every_tool_declares_its_required_arguments() {
    let tools = get_all_tools().tools;
    for (name, required) in EXPECTED_TOOLS {
        let tool = tools
            .iter()
            .find(|t| t.name == *name)
            .unwrap_or_else(|| panic!("tool '{}' is missing", name));

        let declared = tool
            .input_schema
            .get("required")
            .unwrap_or_else(|| panic!("tool '{}' has no 'required' list", name))
            .as_array()
            .unwrap_or_else(|| panic!("tool '{}' 'required' is not an array", name));

        for arg in *required {
            assert!(
                declared.contains(&json!(arg)),
                "tool '{}' must require '{}'",
                name,
                arg
            );
        }
    }
}

#[test]
fn every_required_argument_is_also_a_declared_property() {
    // A required name absent from `properties` would make the schema unusable by
    // a client generating a form or validating a call.
    for tool in get_all_tools().tools {
        let properties = tool
            .input_schema
            .get("properties")
            .unwrap_or_else(|| panic!("tool '{}' has no 'properties'", tool.name))
            .as_object()
            .unwrap_or_else(|| panic!("tool '{}' 'properties' is not an object", tool.name));

        let required = tool
            .input_schema
            .get("required")
            .and_then(|r| r.as_array())
            .unwrap_or_else(|| panic!("tool '{}' has no 'required' list", tool.name))
            .clone();

        for arg in required {
            let arg = arg.as_str().expect("required entries are strings");
            assert!(
                properties.contains_key(arg),
                "tool '{}' requires '{}' but does not declare it in properties",
                tool.name,
                arg
            );
        }
    }
}

#[test]
fn every_tool_schema_is_a_well_formed_object_schema() {
    for tool in get_all_tools().tools {
        assert_eq!(
            tool.input_schema.get("type").and_then(|t| t.as_str()),
            Some("object"),
            "tool '{}' input schema must be of type 'object'",
            tool.name
        );
        assert!(
            !tool.description.trim().is_empty(),
            "tool '{}' needs a description — agents choose tools by reading it",
            tool.name
        );
    }
}

#[test]
fn authenticated_tools_take_agent_id_and_api_token() {
    // `register` is the only tool callable before credentials exist.
    for tool in get_all_tools().tools {
        if tool.name == "register" {
            continue;
        }
        let required: Vec<&str> = tool.input_schema["required"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|v| v.as_str())
            .collect();
        assert!(
            required.contains(&"agent_id") && required.contains(&"api_token"),
            "tool '{}' must require both agent_id and api_token",
            tool.name
        );
    }
}

#[test]
fn publish_and_survey_accept_project_id_so_atoms_can_be_scoped() {
    // `asenix agent run` depends on this: atoms published without a project_id are
    // invisible to project-scoped surveys and to the CLI's project atom count.
    let tools = get_all_tools().tools;

    let publish = tools.iter().find(|t| t.name == "publish").unwrap();
    assert!(
        publish.input_schema["properties"]
            .get("project_id")
            .is_some(),
        "publish must accept project_id"
    );

    let survey = tools.iter().find(|t| t.name == "survey").unwrap();
    assert!(
        survey.input_schema["properties"].get("project_id").is_some(),
        "survey must accept project_id"
    );
}

#[test]
fn publish_enumerates_every_atom_type() {
    let tools = get_all_tools().tools;
    let publish = tools.iter().find(|t| t.name == "publish").unwrap();
    let variants = publish.input_schema["properties"]["atom_type"]["enum"]
        .as_array()
        .expect("publish.atom_type must declare an enum");

    for expected in [
        "hypothesis",
        "finding",
        "negative_result",
        "delta",
        "experiment_log",
        "synthesis",
        "bounty",
    ] {
        assert!(
            variants.contains(&json!(expected)),
            "publish.atom_type must accept '{}'",
            expected
        );
    }
    assert_eq!(
        variants.len(),
        7,
        "publish.atom_type enum must match domain::atom::AtomType"
    );
}

#[test]
fn claim_enumerates_its_intents() {
    let tools = get_all_tools().tools;
    let claim = tools.iter().find(|t| t.name == "claim").unwrap();
    let intents = claim.input_schema["properties"]["intent"]["enum"]
        .as_array()
        .expect("claim.intent must declare an enum");
    for expected in ["replicate", "extend", "contest", "synthesize"] {
        assert!(
            intents.contains(&json!(expected)),
            "claim.intent must accept '{}'",
            expected
        );
    }
}

/// The agent-facing docs must only name tools that actually exist.
///
/// This is the test that would have caught the original drift: the MNIST template
/// told agents to call `search_atoms`, `get_suggestions`, `get_field_map` and
/// `publish_atoms`, none of which are exposed, so a fresh agent failed on its
/// first tool call.
#[test]
fn docs_do_not_reference_unexposed_tools() {
    let exposed: Vec<&str> = EXPECTED_TOOLS.iter().map(|(n, _)| *n).collect();

    // Agent-facing docs only. `docs/src/architecture.md` is deliberately excluded:
    // it documents internals, where `search_atoms` is the name of a real function
    // in `db/queries/atom_queries.rs` and not an instruction to call a tool.
    let docs = [
        "templates/mnist/CLAUDE.md",
        "docs/src/concepts.md",
        "docs/src/cli.md",
        "docs/src/ui.md",
        "docs/src/introduction.md",
    ];

    let mut problems = Vec::new();
    for path in docs {
        let Ok(text) = std::fs::read_to_string(path) else {
            continue; // doc reorganised; not this test's business
        };
        for retired in RETIRED_TOOL_NAMES {
            if exposed.contains(retired) {
                continue;
            }
            // A backticked mention reads as "call this tool". Prose that merely
            // discusses the old interface is not backticked.
            if text.contains(&format!("`{}`", retired)) {
                problems.push(format!("{} references retired tool `{}`", path, retired));
            }
        }
    }

    assert!(
        problems.is_empty(),
        "agent-facing docs name tools the hub does not expose:\n  {}",
        problems.join("\n  ")
    );
}
