//! End-to-end proof, at boot, that the embedding pipeline actually works.
//!
//! # Why this exists
//!
//! Everything the hub is for runs on cosine distance between atom embeddings.
//! That pipeline has a lot of independently breakable joints:
//!
//!   * the semantic endpoint may be unreachable, unauthenticated, or returning
//!     vectors of an unexpected width;
//!   * the encoder's output dimension must match the `VECTOR(n)` column exactly,
//!     and a migration can move one without the other;
//!   * `pgvector` must be installed and the `<=>` operator usable;
//!   * and — the subtle one — even with all of that working, the *geometry* has
//!     to be sane. Embeddings that are technically present but semantically
//!     meaningless produce neighbourhoods that are always empty, which is how
//!     an entire MNIST run came back with `ph_novelty=1` on every atom and
//!     every other pheromone at zero.
//!
//! Each of those failures is silent. None of them stops the server binding a
//! port. They surface hours later as a plot with no structure in it.
//!
//! So before serving traffic, prove the pipeline works on data we control.
//!
//! # What it does
//!
//! Publishes three probe atoms that are deliberate paraphrases of each other,
//! embeds them through the real encoder, writes them to the real table, and
//! then asserts:
//!
//!   1. all three embeddings materialised at the width the schema expects;
//!   2. every probe has at least one neighbour inside the hub's own radius.
//!
//! Then it deletes them.
//!
//! # Why paraphrases
//!
//! Assertion (2) is the one that catches the interesting failures, and it works
//! because of a large, reliable gap between the healthy and broken cases.
//!
//! Three restatements of one finding should embed close together — a real
//! encoder puts them at a cosine distance of roughly 0.05–0.2. The hash
//! fallback, by contrast, derives each vector from the *bytes* of the
//! statement, so paraphrases are as unrelated as any two random strings and
//! land near 1.0. Anything that breaks the semantic half of the encoder pushes
//! the probes apart, and an empty probe neighbourhood is the signal.
//!
//! The probes share identical `conditions`, so the structured half of the
//! hybrid vector is identical across all three. That is deliberate: it is the
//! semantic half being tested, and holding the structured half fixed means a
//! failure can only have come from the semantic side.

use crate::embedding::health::EmbeddingHealth;
use crate::embedding::hybrid::HybridEncoder;
use crate::error::MoteError;
use pgvector::Vector;
use serde_json::json;
use sqlx::{PgPool, Row};
use tracing::{info, warn};

/// Three statements of the same finding. Close in meaning, far apart in bytes —
/// the second property is what makes the hash fallback fail this check.
const PROBE_STATEMENTS: [&str; 3] = [
    "Raising the learning rate to 0.01 improved validation accuracy on the held-out set.",
    "Validation accuracy on the held-out set improved when the learning rate was increased to 0.01.",
    "A learning rate of 0.01 produced higher held-out validation accuracy than the baseline.",
];

/// A self-check failure.
///
/// This deliberately does not reuse [`MoteError`]. `MoteError`'s `Display` is
/// intentionally opaque — it renders every internal error as "encountered
/// unexpected or invalid data" so API responses cannot leak internals. That is
/// right for a response body and exactly wrong here: this error is read by an
/// operator at a terminal, at the moment the hub refuses to boot, and the whole
/// value of the check is in the detail of what it saw.
#[derive(Debug, thiserror::Error)]
pub enum SelfCheckError {
    #[error("{0}")]
    Failed(String),
}

impl From<sqlx::Error> for SelfCheckError {
    fn from(e: sqlx::Error) -> Self {
        SelfCheckError::Failed(format!("embedding self-check database error: {e}"))
    }
}

impl From<MoteError> for SelfCheckError {
    fn from(e: MoteError) -> Self {
        // MoteError's Display is opaque, so reach for Debug to keep the cause.
        SelfCheckError::Failed(format!("embedding self-check encoder error: {e:?}"))
    }
}

type Result<T> = std::result::Result<T, SelfCheckError>;

/// What the self-check observed. Logged at boot so a hub that passes still
/// leaves behind the numbers needed to debug the one that fails.
#[derive(Debug, Clone)]
pub struct SelfCheckReport {
    pub probes: usize,
    pub dimension: usize,
    /// Radius the neighbourhood assertion was made against.
    pub radius: f64,
    pub min_pair_distance: f64,
    pub max_pair_distance: f64,
    /// Probes with at least one neighbour inside `radius`.
    pub probes_with_neighbours: usize,
    /// True if the encoder used the hash fallback for any probe.
    pub degraded: bool,
}

impl SelfCheckReport {
    pub fn summary(&self) -> String {
        format!(
            "{}/{} probes had neighbours within {:.3}; pairwise distance {:.4}–{:.4}; \
             {} dimensions",
            self.probes_with_neighbours,
            self.probes,
            self.radius,
            self.min_pair_distance,
            self.max_pair_distance,
            self.dimension,
        )
    }
}

/// Run the self-check.
///
/// `expected_dimension` is the width the schema and config agree on;
/// `radius` is the neighbourhood cutoff the hub will actually use.
///
/// When `strict` is false the assertions are downgraded to warnings — the check
/// still runs and still reports, but a failure does not stop the boot. That is
/// the `--allow-degraded-embeddings` path: an operator who has already said they
/// do not care about embedding quality should not then be blocked by a check
/// whose entire job is to measure it.
pub async fn run(
    pool: &PgPool,
    encoder: &HybridEncoder,
    health: &EmbeddingHealth,
    expected_dimension: usize,
    radius: f64,
    strict: bool,
) -> Result<SelfCheckReport> {
    // Scope every probe under one id so cleanup is a single predicate, and so
    // two hubs booting against one database cannot see each other's probes.
    let run_id = uuid::Uuid::new_v4().simple().to_string();
    let scope = format!("__selfcheck_{}", &run_id[..12]);

    info!("Running embedding pipeline self-check ({})...", scope);

    let outcome = execute(pool, encoder, expected_dimension, radius, &scope).await;

    // Unconditional. A probe atom left in the corpus is a permanent contaminant
    // of the very geometry this check exists to protect, so cleanup must happen
    // even when — especially when — the check itself failed.
    if let Err(e) = cleanup(pool, &scope).await {
        warn!(
            "Self-check cleanup failed for {}: {}. Remove leftovers with: \
             DELETE FROM atoms WHERE domain = '{}';",
            scope, e, scope
        );
    }

    let report = outcome?;

    if report.degraded {
        health.mark_self_check_failed(
            "startup self-check saw the encoder fall back to statement hashes",
        );
    }

    let neighbourhoods_ok = report.probes_with_neighbours == report.probes;
    if neighbourhoods_ok && !report.degraded {
        info!("Embedding self-check passed — {}", report.summary());
        return Ok(report);
    }

    // The probes are paraphrases, so an empty neighbourhood is not a tuning
    // problem to be fixed by widening the radius — it means the embeddings do
    // not encode meaning.
    let detail = format!(
        "embedding pipeline self-check FAILED — {}. Three paraphrases of one \
         finding did not land in each other's neighbourhoods, which means the \
         embeddings do not carry semantic similarity. Every pheromone value, \
         neighbourhood and emergence metric computed from them would be noise.",
        report.summary()
    );

    if strict {
        // Logged as well as returned: the caller turns this into a process exit
        // and some launchers show only the exit code.
        tracing::error!("{}", detail);
        Err(SelfCheckError::Failed(format!(
            "{detail}\n\nCheck that a semantic embedding endpoint is reachable \
             (EMBEDDING_API_URL / EMBEDDING_API_KEY) and that it returns \
             {expected_dimension}-dimension-compatible vectors. To start anyway, \
             pass --allow-degraded-embeddings."
        )))
    } else {
        warn!("{} (continuing: --allow-degraded-embeddings)", detail);
        Ok(report)
    }
}

async fn execute(
    pool: &PgPool,
    encoder: &HybridEncoder,
    expected_dimension: usize,
    radius: f64,
    scope: &str,
) -> Result<SelfCheckReport> {
    // atoms.author_agent_id is a foreign key, so the probes need an author.
    sqlx::query(
        "INSERT INTO agents (agent_id, public_key, confirmed, created_at)
         VALUES ($1, $2, true, NOW()) ON CONFLICT (agent_id) DO NOTHING",
    )
    .bind(scope)
    .bind(scope.as_bytes())
    .execute(pool)
    .await?;

    let mut degraded = false;

    for (i, statement) in PROBE_STATEMENTS.iter().enumerate() {
        let atom_id = format!("{}_{}", scope, i);
        let atom = probe_atom(&atom_id, statement, scope);

        let encoded = encoder.encode(&atom).await?;
        degraded |= encoded.semantic_degraded;

        // Catches an encoder and a schema that have drifted apart — the insert
        // below would fail anyway, but with a pgvector type error rather than
        // something an operator can act on.
        if encoded.len() != expected_dimension {
            return Err(SelfCheckError::Failed(format!(
                "embedding self-check: encoder produced {} dimensions but the \
                 schema and config expect {}. A migration and the encoder \
                 configuration have drifted apart.",
                encoded.len(),
                expected_dimension
            )));
        }

        // `archived = true` is the isolation mechanism. Every production query
        // — calibration, survey, neighbourhood propagation, metrics — filters
        // `NOT archived`, so the probes are invisible to all of them while they
        // exist. The self-check's own queries below deliberately do not filter
        // on it, which is the only place they are visible from.
        //
        // `project_id` stays NULL because atoms.project_id is a foreign key to
        // projects, and inventing a throwaway project row would make the probes
        // briefly visible in the project list.
        sqlx::query(
            "INSERT INTO atoms (
                atom_id, type, domain, statement, conditions,
                author_agent_id, signature, embedding_status, embedding,
                embedding_degraded, archived
             ) VALUES ($1, 'finding', $2, $3, $4, $2,
                       decode('00', 'hex'), 'ready', $5, $6, true)",
        )
        .bind(&atom_id)
        .bind(scope)
        .bind(*statement)
        .bind(&atom.conditions)
        .bind(Vector::from(encoded.vector.clone()))
        .bind(encoded.semantic_degraded)
        .execute(pool)
        .await?;
    }

    // Assertion 1: the vectors are actually on disk, readable, and the right
    // width. Reading them back rather than trusting the insert also proves the
    // column round-trips through pgvector.
    let materialised: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM atoms
         WHERE domain = $1 AND embedding IS NOT NULL AND embedding_status = 'ready'",
    )
    .bind(scope)
    .fetch_one(pool)
    .await?;

    if materialised != PROBE_STATEMENTS.len() as i64 {
        return Err(SelfCheckError::Failed(format!(
            "embedding self-check: {} of {} probe embeddings materialised. The \
             embedding column is not accepting writes.",
            materialised,
            PROBE_STATEMENTS.len()
        )));
    }

    // Assertion 2: geometry. One query does both the pairwise distance range
    // and the per-probe neighbour count, so the numbers reported cannot
    // disagree with the ones asserted on.
    let row = sqlx::query(
        "WITH pairs AS (
             SELECT a.atom_id AS a_id,
                    (a.embedding <=> b.embedding)::float8 AS d
             FROM atoms a
             JOIN atoms b
               ON b.domain = a.domain AND b.atom_id <> a.atom_id
             WHERE a.domain = $1
         )
         SELECT
             MIN(d) AS min_d,
             MAX(d) AS max_d,
             COUNT(DISTINCT a_id) FILTER (WHERE d < $2) AS with_neighbours
         FROM pairs",
    )
    .bind(scope)
    .bind(radius)
    .fetch_one(pool)
    .await?;

    let min_pair_distance: f64 = row.try_get::<Option<f64>, _>("min_d")?.unwrap_or(f64::NAN);
    let max_pair_distance: f64 = row.try_get::<Option<f64>, _>("max_d")?.unwrap_or(f64::NAN);
    let probes_with_neighbours: i64 = row.try_get::<Option<i64>, _>("with_neighbours")?.unwrap_or(0);

    Ok(SelfCheckReport {
        probes: PROBE_STATEMENTS.len(),
        dimension: expected_dimension,
        radius,
        min_pair_distance,
        max_pair_distance,
        probes_with_neighbours: probes_with_neighbours as usize,
        degraded,
    })
}

async fn cleanup(pool: &PgPool, scope: &str) -> Result<()> {
    // Edges first — nothing should have created any, but a probe row surviving
    // on a foreign key is exactly the leak this function exists to prevent.
    sqlx::query(
        "DELETE FROM edges WHERE source_id IN (SELECT atom_id FROM atoms WHERE domain = $1)
                              OR target_id IN (SELECT atom_id FROM atoms WHERE domain = $1)",
    )
    .bind(scope)
    .execute(pool)
    .await?;

    sqlx::query("DELETE FROM atoms WHERE domain = $1")
        .bind(scope)
        .execute(pool)
        .await?;

    sqlx::query("DELETE FROM agents WHERE agent_id = $1")
        .bind(scope)
        .execute(pool)
        .await?;

    Ok(())
}

fn probe_atom(atom_id: &str, statement: &str, scope: &str) -> crate::domain::atom::Atom {
    use crate::domain::atom::{Atom, AtomType, EmbeddingStatus, Lifecycle};

    Atom {
        atom_id: atom_id.to_string(),
        atom_type: AtomType::Finding,
        domain: scope.to_string(),
        project_id: None,
        statement: statement.to_string(),
        // Identical across all three probes, so the structured half of the
        // hybrid vector is a constant and only the semantic half is under test.
        conditions: json!({ "learning_rate": 0.01 }),
        metrics: None,
        provenance: json!({ "self_check": true }),
        author_agent_id: scope.to_string(),
        created_at: chrono::Utc::now(),
        signature: vec![],
        artifact_tree_hash: None,
        confidence: 0.5,
        ph_attraction: 0.0,
        ph_repulsion: 0.0,
        ph_novelty: 1.0,
        ph_disagreement: 0.0,
        embedding: None,
        embedding_status: EmbeddingStatus::Pending,
        repl_exact: 0,
        repl_conceptual: 0,
        repl_extension: 0,
        traffic: 0,
        lifecycle: Lifecycle::Provisional,
        retracted: false,
        retraction_reason: None,
        ban_flag: false,
        archived: false,
        probationary: false,
        summary: None,
    }
}
