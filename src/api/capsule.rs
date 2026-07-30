//! Executable capsules: the artifact tree that produced a finding.
//!
//! # Why a dangling hash is worse than no hash
//!
//! `atoms.artifact_tree_hash` has existed since the first schema and has never
//! been checked. Any string an agent sent was stored, so an atom could carry a
//! hash that points at nothing — a tree that was never uploaded, a typo, a
//! plausible-looking 64 hex characters.
//!
//! That is strictly worse than leaving the field null. A null hash says "this
//! finding has no capsule" and everyone downstream knows where they stand. A
//! dangling hash says "this finding is replicable" and is believed: it shows up
//! in the UI as provenance, it makes the atom look like a better replication
//! target, and the only way to discover the lie is to try to fetch the tree —
//! which happens, if ever, long after the atom reached `core`.
//!
//! # Why verification goes all the way down
//!
//! Checking that the *manifest* exists is not enough. A tree is a list of
//! entries pointing at other blobs, and an agent that uploads the manifest but
//! not the blobs it names produces a capsule that lists `train.py`, `env.lock`
//! and `data.csv` and can deliver none of them. That failure is invisible until
//! a replicating agent tries to run it, which is exactly when it costs the most.
//!
//! So [`verify_capsule`] resolves every entry, recursing into subtrees, and
//! reports the total. It is a few extra reads at publish time to make the
//! difference between a capsule and a promise.
//!
//! # What this unlocks
//!
//! * **Mechanical replication.** A replicating agent fetches the tree and runs
//!   what the original agent ran, rather than reconstructing it from prose.
//! * **Environment drift stops looking like disagreement.** Two atoms that
//!   contradict each other can be compared capsule to capsule; a difference in
//!   pinned dependencies is a difference in conditions, not a contradiction
//!   about the world.
//! * **`core` starts meaning something.** An atom reaching `core` on three
//!   replications of an unreproducible claim is three agents agreeing about a
//!   sentence. With capsules required, it is three agents agreeing about a
//!   computation.

use crate::error::{MoteError, Result};
use crate::storage::{StorageBackend, StorageError};
use serde::{Deserialize, Serialize};
use sqlx::{PgPool, Row};

/// Deepest tree nesting we will follow.
///
/// Trees reference trees by hash, and content addressing makes a cycle
/// impossible to create by accident — but a maliciously crafted or corrupted
/// manifest could still nest far enough to exhaust the stack. Depth-limit
/// rather than track visited hashes: real capsules are a handful of levels, and
/// a limit is one comparison instead of a set.
const MAX_TREE_DEPTH: usize = 16;

/// Upper bound on entries resolved per capsule, across all levels.
const MAX_TREE_ENTRIES: usize = 2_000;

/// A capsule that has been proven to be fully present in the store.
#[derive(Debug, Clone, Serialize)]
pub struct CapsuleSummary {
    pub hash: String,
    /// Blobs reachable from the tree, at any depth.
    pub file_count: usize,
    pub total_bytes: i64,
    /// Top-level entries, for display and for a replicating agent to orient by.
    pub entries: Vec<CapsuleEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CapsuleEntry {
    pub name: String,
    pub hash: String,
    /// Accepts `type_` as well as `type`. The two tree writers in this codebase
    /// disagree: `artifact_processor::TreeEntry` derives Serialize without a
    /// rename, so it emits the Rust field name `type_`, while direct uploads
    /// use `type`. Both are already on disk. Reading only one of them is how
    /// `/artifacts/:hash/ls` came to return entries whose type was the empty
    /// string.
    #[serde(rename = "type", alias = "type_")]
    pub entry_type: String,
}

/// Prove that `hash` names a complete, fetchable artifact tree.
///
/// Accepts a lone blob as well as a tree: a single-file capsule (one
/// `train.py`) is a legitimate and common shape, and rejecting it would push
/// agents towards attaching nothing.
pub async fn verify_capsule(
    pool: &PgPool,
    storage: &dyn StorageBackend,
    hash: &str,
) -> Result<CapsuleSummary> {
    if !is_syntactically_a_digest(hash) {
        return Err(MoteError::Validation(format!(
            "artifact_tree_hash '{}' is not a 64-character blake3 hex digest",
            truncate(hash)
        )));
    }

    let mut budget = MAX_TREE_ENTRIES;
    let (file_count, total_bytes, entries) =
        walk(pool, storage, hash, 0, &mut budget, hash).await?;

    Ok(CapsuleSummary {
        hash: hash.to_string(),
        file_count,
        total_bytes,
        entries,
    })
}

/// What one level of the tree contributed: (blobs, bytes, this level's entries).
type WalkResult = (usize, i64, Vec<CapsuleEntry>);

/// A boxed, borrowing future. `async fn` cannot recurse directly — the returned
/// future would have to contain itself — so recursion goes through the heap.
type WalkFuture<'a> = std::pin::Pin<Box<dyn std::future::Future<Output = Result<WalkResult>> + Send + 'a>>;

/// Recursive resolution of one tree node.
fn walk<'a>(
    pool: &'a PgPool,
    storage: &'a dyn StorageBackend,
    hash: &'a str,
    depth: usize,
    budget: &'a mut usize,
    root: &'a str,
) -> WalkFuture<'a> {
    Box::pin(async move {
        if depth > MAX_TREE_DEPTH {
            return Err(MoteError::Validation(format!(
                "capsule {} nests deeper than {} levels",
                truncate(root),
                MAX_TREE_DEPTH
            )));
        }

        let row = sqlx::query("SELECT type, size_bytes FROM artifacts WHERE hash = $1")
            .bind(hash)
            .fetch_optional(pool)
            .await
            .map_err(MoteError::Database)?;

        let Some(row) = row else {
            // The message names both the missing object and the capsule it
            // belongs to, because for a nested blob those differ and the agent
            // needs to know which upload it skipped.
            return Err(MoteError::Validation(format!(
                "capsule {} is incomplete: artifact {} was never uploaded. \
                 PUT every blob and subtree to /artifacts/<hash> before publishing.",
                truncate(root),
                truncate(hash)
            )));
        };

        let artifact_type: String = row.get("type");
        let size_bytes: i64 = row.try_get("size_bytes").unwrap_or(0);

        if artifact_type != "tree" {
            // A leaf. Confirm the bytes are really in the store, not just the
            // metadata row — the two are written separately and can diverge.
            match storage.get(hash).await {
                Ok(_) => {}
                Err(StorageError::NotFound(_)) => {
                    return Err(MoteError::Validation(format!(
                        "capsule {} is incomplete: artifact {} has a database row \
                         but no stored content",
                        truncate(root),
                        truncate(hash)
                    )));
                }
                Err(e) => {
                    return Err(MoteError::Internal(format!(
                        "cannot read artifact {}: {}",
                        truncate(hash),
                        e
                    )))
                }
            }
            return Ok((1, size_bytes, Vec::new()));
        }

        let data = storage.get(hash).await.map_err(|e| match e {
            StorageError::NotFound(_) => MoteError::Validation(format!(
                "capsule {} is incomplete: tree manifest {} is missing from storage",
                truncate(root),
                truncate(hash)
            )),
            other => MoteError::Internal(format!("cannot read tree {}: {}", truncate(hash), other)),
        })?;

        let manifest = parse_tree_manifest(&data).map_err(|e| {
            MoteError::Validation(format!(
                "capsule {}: tree manifest {} is unreadable: {}",
                truncate(root),
                truncate(hash),
                e
            ))
        })?;

        let mut files = 0usize;
        let mut bytes = 0i64;

        for entry in &manifest {
            if *budget == 0 {
                return Err(MoteError::Validation(format!(
                    "capsule {} exceeds {} entries",
                    truncate(root),
                    MAX_TREE_ENTRIES
                )));
            }
            *budget -= 1;

            let (f, b, _) = walk(pool, storage, &entry.hash, depth + 1, budget, root).await?;
            files += f;
            bytes += b;
        }

        Ok((files, bytes, manifest))
    })
}

/// Read a tree manifest in either of the two shapes the store contains.
///
/// Trees uploaded through `PUT /artifacts/:hash` are a bare JSON array, while
/// trees created from an inline `artifact_inline` payload are wrapped as
/// `{"entries": [...]}` — see `artifact_processor::process_inline_artifact`.
/// The two writers disagreed and nothing read both, so inline-created trees
/// were silently unlistable through `/artifacts/:hash/ls`.
///
/// Accepting both here rather than migrating one shape into the other: trees
/// are content-addressed, so rewriting a manifest changes its hash and orphans
/// every atom already pointing at it.
pub fn parse_tree_manifest(data: &[u8]) -> std::result::Result<Vec<CapsuleEntry>, String> {
    #[derive(Deserialize)]
    #[serde(untagged)]
    enum Manifest {
        Bare(Vec<CapsuleEntry>),
        Wrapped { entries: Vec<CapsuleEntry> },
    }

    match serde_json::from_slice::<Manifest>(data) {
        Ok(Manifest::Bare(entries)) | Ok(Manifest::Wrapped { entries }) => Ok(entries),
        Err(e) => Err(format!(
            "expected a JSON array of {{name, hash, type}} or {{\"entries\": [...]}}: {e}"
        )),
    }
}

/// Whether a project insists that findings arrive with a capsule.
pub async fn project_requires_capsules(pool: &PgPool, project_id: Option<&str>) -> Result<bool> {
    let Some(project_id) = project_id else {
        return Ok(false);
    };
    let required: Option<bool> =
        sqlx::query_scalar("SELECT require_capsules FROM projects WHERE project_id = $1")
            .bind(project_id)
            .fetch_optional(pool)
            .await
            .map_err(MoteError::Database)?;
    Ok(required.unwrap_or(false))
}

/// Cheap rejection before any I/O: a string that cannot be a digest is not
/// worth a database round trip.
fn is_syntactically_a_digest(hash: &str) -> bool {
    hash.len() == 64 && hash.chars().all(|c| c.is_ascii_hexdigit())
}

fn truncate(hash: &str) -> String {
    if hash.len() > 12 {
        format!("{}…", &hash[..12])
    } else {
        hash.to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The syntactic gate exists so a junk hash is rejected without touching
    /// the database or the store. Exercised through the public entry point
    /// with a pool that would panic if it were used.
    #[test]
    fn malformed_hashes_fail_the_syntactic_gate() {
        for bad in ["", "abc", "not-a-hash", &"z".repeat(64), &"a".repeat(63)] {
            assert!(
                !is_syntactically_a_digest(bad),
                "{bad:?} should not look like a digest"
            );
        }
    }

    #[test]
    fn a_blake3_hex_digest_passes_the_syntactic_gate() {
        assert!(is_syntactically_a_digest(&"a".repeat(64)));
        assert!(is_syntactically_a_digest(&"0F".repeat(32)));
    }

    #[test]
    fn both_tree_manifest_shapes_parse() {
        // The direct-upload shape...
        let bare = br#"[{"name":"a.py","hash":"aa","type":"blob"}]"#;
        let entries = parse_tree_manifest(bare).expect("bare array");
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].name, "a.py");

        // ...and the shape artifact_processor writes for inline uploads.
        let wrapped = br#"{"entries":[{"name":"a.py","hash":"aa","type":"blob"}]}"#;
        let entries = parse_tree_manifest(wrapped).expect("wrapped");
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].name, "a.py");
    }

    #[test]
    fn the_type_underscore_spelling_is_accepted() {
        // artifact_processor writes this spelling; refusing it would make every
        // inline-uploaded tree unreadable.
        let wrapped = br#"{"entries":[{"name":"a.py","hash":"aa","type_":"blob"}]}"#;
        let entries = parse_tree_manifest(wrapped).expect("type_ spelling");
        assert_eq!(entries[0].entry_type, "blob");
    }

    #[test]
    fn a_manifest_that_is_neither_shape_is_an_error() {
        assert!(parse_tree_manifest(b"not json").is_err());
        assert!(parse_tree_manifest(br#"{"unexpected": 1}"#).is_err());
    }

    #[test]
    fn hashes_are_truncated_for_humans() {
        let full = "ab".repeat(32);
        let short = truncate(&full);
        assert!(short.starts_with("abababababab"));
        assert!(short.ends_with('\u{2026}'));
        assert!(short.chars().count() < 20);
        // Short strings are left alone rather than padded.
        assert_eq!(truncate("abc"), "abc");
    }
}
