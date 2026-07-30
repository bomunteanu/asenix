use serde::{Deserialize, Serialize};
use chrono::{DateTime, Utc};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Atom {
    pub atom_id: String,
    pub atom_type: AtomType,
    pub domain: String,
    pub project_id: Option<String>,
    pub statement: String,
    pub conditions: serde_json::Value,
    pub metrics: Option<serde_json::Value>,
    pub provenance: serde_json::Value,
    pub author_agent_id: String,
    pub created_at: DateTime<Utc>,
    pub signature: Vec<u8>,
    pub artifact_tree_hash: Option<String>,
    
    // Mutable meta fields
    pub confidence: f64,
    pub ph_attraction: f64,
    pub ph_repulsion: f64,
    pub ph_novelty: f64,
    pub ph_disagreement: f64,
    pub embedding: Option<Vec<f64>>,
    pub embedding_status: EmbeddingStatus,
    pub repl_exact: i32,
    pub repl_conceptual: i32,
    pub repl_extension: i32,
    pub traffic: i32,
    pub lifecycle: Lifecycle,
    pub retracted: bool,
    pub retraction_reason: Option<String>,
    pub ban_flag: bool,
    pub archived: bool,
    pub probationary: bool,
    pub summary: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum AtomType {
    Hypothesis,
    Finding,
    NegativeResult,
    Delta,
    ExperimentLog,
    Synthesis,
    Bounty,
}

impl std::fmt::Display for AtomType {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            AtomType::Hypothesis => write!(f, "hypothesis"),
            AtomType::Finding => write!(f, "finding"),
            AtomType::NegativeResult => write!(f, "negative_result"),
            AtomType::Delta => write!(f, "delta"),
            AtomType::ExperimentLog => write!(f, "experiment_log"),
            AtomType::Synthesis => write!(f, "synthesis"),
            AtomType::Bounty => write!(f, "bounty"),
        }
    }
}

impl AtomType {
    /// Every variant, in declaration order. Used to assert `Display`/`parse_db`
    /// stay in sync with the database CHECK constraint.
    pub const ALL: [AtomType; 7] = [
        AtomType::Hypothesis,
        AtomType::Finding,
        AtomType::NegativeResult,
        AtomType::Delta,
        AtomType::ExperimentLog,
        AtomType::Synthesis,
        AtomType::Bounty,
    ];

    /// Parse the `atoms.type` column. Inverse of `Display`.
    pub fn parse_db(s: &str) -> Option<Self> {
        Some(match s {
            "hypothesis" => AtomType::Hypothesis,
            "finding" => AtomType::Finding,
            "negative_result" => AtomType::NegativeResult,
            "delta" => AtomType::Delta,
            "experiment_log" => AtomType::ExperimentLog,
            "synthesis" => AtomType::Synthesis,
            "bounty" => AtomType::Bounty,
            _ => return None,
        })
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum EmbeddingStatus {
    Pending,
    Ready,
}

impl std::fmt::Display for EmbeddingStatus {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            EmbeddingStatus::Pending => write!(f, "pending"),
            EmbeddingStatus::Ready => write!(f, "ready"),
        }
    }
}

impl EmbeddingStatus {
    pub const ALL: [EmbeddingStatus; 2] = [EmbeddingStatus::Pending, EmbeddingStatus::Ready];

    /// Parse the `atoms.embedding_status` column. Inverse of `Display`.
    pub fn parse_db(s: &str) -> Option<Self> {
        Some(match s {
            "pending" => EmbeddingStatus::Pending,
            "ready" => EmbeddingStatus::Ready,
            _ => return None,
        })
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum Lifecycle {
    Provisional,
    Replicated,
    Core,
    Contested,
    Resolved,
    Retracted,
}

impl std::fmt::Display for Lifecycle {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Lifecycle::Provisional => write!(f, "provisional"),
            Lifecycle::Replicated => write!(f, "replicated"),
            Lifecycle::Core => write!(f, "core"),
            Lifecycle::Contested => write!(f, "contested"),
            Lifecycle::Resolved => write!(f, "resolved"),
            Lifecycle::Retracted => write!(f, "retracted"),
        }
    }
}

impl Lifecycle {
    /// Every variant. Must match the `atoms_lifecycle_check` CHECK constraint
    /// (see migrations/013_fix_lifecycle_constraint.sql).
    pub const ALL: [Lifecycle; 6] = [
        Lifecycle::Provisional,
        Lifecycle::Replicated,
        Lifecycle::Core,
        Lifecycle::Contested,
        Lifecycle::Resolved,
        Lifecycle::Retracted,
    ];

    /// Parse the `atoms.lifecycle` column. Inverse of `Display`.
    ///
    /// Anything that reads this column must go through here. Hand-rolled copies of
    /// this match previously omitted `Resolved`/`Retracted`, which made whole
    /// queries fail once the lifecycle worker promoted a single atom.
    pub fn parse_db(s: &str) -> Option<Self> {
        Some(match s {
            "provisional" => Lifecycle::Provisional,
            "replicated" => Lifecycle::Replicated,
            "core" => Lifecycle::Core,
            "contested" => Lifecycle::Contested,
            "resolved" => Lifecycle::Resolved,
            "retracted" => Lifecycle::Retracted,
            _ => return None,
        })
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AtomInput {
    pub atom_type: AtomType,
    pub domain: String,
    pub project_id: Option<String>,
    pub statement: String,
    pub conditions: serde_json::Value,
    pub metrics: Option<serde_json::Value>,
    pub provenance: serde_json::Value,
    pub signature: Vec<u8>,
    pub artifact_tree_hash: Option<String>, // Keep for backward compatibility
    pub artifact_inline: Option<crate::api::artifact_processor::InlineArtifact>, // New inline support
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Provenance {
    pub parent_ids: Vec<String>,
    pub code_hash: Option<String>,
    pub environment: Option<String>,
    pub dataset_fingerprint: Option<String>,
    pub experiment_ref: Option<String>,
    pub method_description: Option<String>,
}
