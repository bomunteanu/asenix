# Asenix — Current State

> Last updated: 2026-07-30. Supersedes the prior STATE.md (2026-03-24).
> Plans 00–07 are fully executed. This documents what was built, what works, and what has been debugged since the first live experiment runs.

---

## 2026-07-30 — Trustworthy instrument, and the experiment

Eight pieces of work, in two groups: making the hub's own numbers trustworthy,
and building the experiment that can tell whether the coordination mechanism
actually does anything.

### Making the instrument trustworthy

**CI against Postgres + pgvector.** `.github/workflows/ci.yml` runs the whole
suite — lib, unit and integration — against a `pgvector/pgvector:pg17` service
container with migrations applied by hand in filename order (a service container
has no volume mount, so it cannot use the `docker-entrypoint-initdb.d` trick
`docker-compose.test.yml` relies on). Integration tests run single-threaded
because each one truncates the shared database on entry.

**Degraded embeddings are detected and refused.** This was the highest-risk
silent failure in the system, and it was the *default* behaviour: `HybridEncoder`
substitutes a hash of the statement whenever the semantic endpoint is missing,
and nothing noticed. Measured: three paraphrases of one finding embed at cosine
distance **0.92–1.01** under the fallback versus **0.006–0.012** with a real
encoder. Every neighbourhood was empty and every pheromone value was noise.

- `src/embedding/health.rs` — process-wide `EmbeddingHealth`, sticky for the
  process lifetime (the encoder recovering does not un-poison the corpus).
- `migrations/015` — `atoms.embedding_degraded`, so a poisoned corpus survives a
  restart as evidence and can be repaired with
  `UPDATE atoms SET embedding_status='pending' WHERE embedding_degraded`.
- Radius calibration gained `RadiusSource::Degraded` and measures over clean
  atoms only. It can no longer report `measured` when either the process or the
  corpus is contaminated.
- `/health` reports `status: "degraded"` at the top level, plus
  `semantic_degraded`, `degraded_atoms` and a detail object. `/metrics` gains
  `mote_semantic_embeddings_degraded`, `mote_degraded_atoms` and
  `mote_embedding_encodes_total{semantic="real"|"fallback"}`.
- The hub **refuses to start** when degraded, unless `--allow-degraded-embeddings`.

**The local embedder is wired in.** `EmbeddingProvider`/`LocalEmbedder` were
fully implemented and never used — `HybridEncoder` only ever called the HTTP
`SemanticEncoder`, which is why the default path silently degraded. The hybrid
encoder now takes an `EmbeddingProvider`, defaulting to the in-process ONNX
model. A hub with no configuration at all now produces real embeddings.

**Startup self-check.** `src/embedding/self_check.rs` publishes three
paraphrases of one finding, embeds them through the real encoder, writes them to
the real table, asserts all three materialise at the schema's width and that
every probe has a neighbour inside the hub's own radius, then deletes them. The
~100× distance gap above is what makes the assertion discriminating. Probes are
inserted `archived = true`, so every production query ignores them while they
exist; cleanup is unconditional. Skip with `--skip-startup-self-check`.

### The experiment

**Ablation harness.** `asenix sweep --arms pheromone,independent,random --budget N --seeds 5`.

Survey is now swappable per project (`migrations/016`, `src/domain/survey.rs`):

| Arm | Sees others' atoms | Ranking |
|-----|--------------------|---------|
| `pheromone` | yes | the existing hand-scaled product |
| `random` | yes | none (uniform sample, seen-penalty retained) |
| `independent` | no | n/a |
| `surrogate` | yes | Expected Improvement (see below) |

The arm lives on the project, not in the survey call, so an agent cannot select
its own arm. Each (arm, seed) pair is its own project cloned from a template, so
arms never share a corpus. The unit of budget is an *episode* — one `claude -p`
invocation, whose cost is read from its own `result` event — which makes each
episode one point on the curve. `scripts/plot_sweep.py` renders best-metric
against cumulative spend (pure stdlib; matplotlib optional for the figure).

The sweep refuses to run against a degraded hub, and stops a cell that starts
producing degraded atoms mid-run.

**Executable capsules.** `atoms.artifact_tree_hash` had been in the schema since
the beginning and was never validated — an atom could advertise provenance that
pointed at nothing, which is worse than advertising none. `src/api/capsule.rs`
resolves the whole tree at publish time, recursing into subtrees and confirming
every blob is really in the store. `get_atom` and `claim` return the resolved
capsule so a replicating agent can fetch what produced the finding.
`migrations/017` adds per-project `require_capsules`, which is what makes `core`
mean three agents agreed about a computation rather than about a sentence.

Two latent bugs surfaced while doing this: the inline-artifact path writes tree
manifests as `{"entries": [...]}` with a `type_` field while the direct-upload
path writes a bare array with `type`, so inline-created trees could never be
listed through `/artifacts/:hash/ls`. Both readers now accept both shapes.

**Surrogate model behind survey.** `src/domain/surrogate.rs` fits the objective
metric as a function of position — Nadaraya–Watson kernel regression over the
existing hybrid embeddings — and ranks by Expected Improvement. The kernel
length scale is the *measured* neighbourhood radius, not a new constant.
`migrations/018` adds `objective_metric` and `objective_goal`, so a minimising
objective is handled by orienting the values rather than by hoping.

Added as a fourth arm rather than as the new default: whether a principled
acquisition function beats the tuned product is a question the sweep can answer,
and swapping the default before measuring would be the same act of faith the
product already represents.

**Space expansion as a first-class event.** `condition_registry` recorded *that*
a key existed and nothing else. `migrations/019` adds `space_expansions` (one row
per first introduction, scoped per project so each ablation cell expands its own
space) and `atoms.expanded_space`. The expansion/exploitation ratio is exposed on
`/projects/:id/progress`, in `/metrics`, and in every sweep episode row — so the
question of whether coordination shifts the balance between widening the space
and searching within it is measurable against spend.

### Status

```
cargo test --lib          →  87 passed
cargo test --test unit    → 204 passed
cargo test --bin asenix   →  53 passed
cargo test --test integration → 148 passed
                            ─────────────
                             492 passed, 0 failed
```

A pristine database applies all 19 migrations through `sqlx::migrate!`, the
self-check passes, and the hub boots.

**Superseded — the sweep has now been run.** See the next section and
`SWEEP-RESULTS.md`.

---

## 2026-07-30 (later) — the sweep was run

Full write-up in `SWEEP-RESULTS.md`. Summary.

### Three defects that each made the sweep unable to measure its own question

**The metric column had two incompatible readers.** The agent protocol in
`templates/` documents `metrics` as an array of `{name, value, direction}`;
`get_project_progress` and the surrogate arm's SQL read it as an object,
`{"accuracy": 0.99}`. On a jsonb array `metrics -> 'accuracy'` is NULL rather
than an error, so each reader silently saw "no metrics" for the other's shape.
Measured on one identical 48-atom corpus:

| metrics shape | `best_metric` | `ph_attraction` |
|---|---|---|
| array (documented) | `None` | 3.20 avg |
| object (used by tests) | 0.9818 | **0.0000, all 48/48** |

No shape worked for both. Follow the documented protocol and the sweep's output
curve has no y-values; use the other and `ph_attraction` is identically zero,
which drives the whole suggestion score to zero and makes the pheromone arm an
arbitrary tie-break. The surrogate arm was reading the objective through the
same lookup, found no incumbent, and silently fell back to pheromone scores —
so that arm was the treatment arm compared against itself.

It survived 492 tests because `survey_mode_tests::insert_measured_atom`
hardcodes `ph_attraction = 1.0`, so the worker that derives it from metrics is
never in the loop. Every reader now accepts both shapes; six tests added.

**Registration was capped below what a sweep needs.** `POST /register` allows 5
per IP per hour; the sweep registers one agent per agent per episode, so
`--arms a,b,c --seeds 5` asks for hundreds and dies on the sixth — and
`register_one_agent` called `std::process::exit(1)`, discarding cells already
paid for. A valid owner JWT now bypasses the limiter (anonymous callers still
capped; a forged token still capped), and failure returns an error instead of
killing the process. Noted in passing: `/rpc` `register` reaches the same code
with no limiter at all.

**A failed agent looked free.** `claude` reports `total_cost_usd: 0` alongside
`is_error: true`; `accumulate_cost` took that as an observed zero, defeating
the estimate-charging that exists to stop a crash-looping cell. Eight dead
episodes recorded as a full cell at `$0.00`. Errored results are no longer
observed cost, and a cell whose every agent fails now stops.

### Calibration has a third state

Radius calibration on a realistic corpus landed *below* the minimum clamp and
reported `clamped`, not `measured` — the opposite failure to the one the
calibration work was written for. `/health` exposes
`neighbourhood_radius_source`, so it is visible, but `clamped` at the floor
reads as healthy and nothing warns. Not addressed.

### What the run found

No LLM ran: this machine authenticates through a host-held OAuth session with
no credential a `claude -p` subprocess can read, so all 8 agents in the first
attempt failed on "Not logged in" (spend: $0.00). The sweep was then run
against `scripts/scripted_agent.py`, a fixed local-search policy behind the
same interface — **a simulated colony, not a language model**. It holds no
state across episodes, so the hub is the only thing that can carry a result
from one episode to the next.

12 cells × 10 episodes, twice, 0 agent failures. Pooled, 6 cells per arm:

| arm | best @ common spend | episodes to ≥0.95 |
|---|---|---|
| surrogate | 0.9889 (sd 0.000) | 3.7 (6/6 cells) |
| random | 0.9815 (sd 0.012) | 4.8 (6/6) |
| pheromone | 0.9222 (sd 0.163) | 6.8 (5/6) |
| independent | 0.6037 (sd 0.083) | never (0/6) |

Coordination is worth a great deal: any arm that sees other episodes' atoms
lands at 0.92–0.99, the one that cannot lands at 0.60 and never reaches 0.95 in
twelve tries (t = 4.3 to 11.3). The hand-scaled pheromone ranking is not
earning its place — no better than an unranked uniform sample on either metric,
significantly slower than the surrogate to reach the bar (t = 4.22), and the
only arm with a cell that failed to converge. The surrogate arm, added last
commit specifically so the sweep could judge it, wins on this task.

Caveats that matter: one synthetic task, one scripted policy, no language
model, 6 cells per arm. Also, the pheromone score weights *novelty* upward
while the protocol tells agents to build on what they are shown — the hub ranks
partly for exploration and the protocol asks for exploitation, and an
exploit-only scripted policy makes that mismatch maximally visible.

### Added

- `templates/spiral/` — pure-stdlib task, 0.07–4.8s per experiment against
  MNIST's 1–3 minutes, so a fixed budget buys an order of magnitude more
  episodes. No torch or pip needed.
- `scripts/arm_discrimination.py` — zero-cost check that the arms differ.
- `scripts/scripted_agent.py` — the `claude -p` stand-in.
- `scripts/summarise_sweep.py` — per-cell detail and Welch t behind
  `plot_sweep.py`'s arm means; pools multiple runs.

```
cargo test --lib              →  87 passed
cargo test --test unit        → 209 passed
cargo test --bin asenix       →  56 passed
cargo test --test integration → 148 passed
                              ─────────────
                               500 passed, 0 failed     (clippy clean)
```

---

## 2026-07-30 (later still) — the ablation with real Sonnet 5 agents

`claude -p` can now authenticate on this machine, so the sweep was re-run for
real: **193 episodes, $75.36, 0 agent failures**, every agent a Sonnet 5
instance. Full write-up in `SWEEP-RESULTS.md` Part 2.

**The spiral task had to be replaced.** A textbook prior guess scores 0.9833
against its 0.9889 ceiling with no search at all — that answer is already in
the model's weights, so every arm ties on experiment one. A task solvable from
priors tests recall, not research, and a colony is irrelevant to recall.
`templates/smalldata/` replaces it: 50 samples, 30% label noise, where "train
longer" and "add capacity" both overfit. Calibrated before use — prior guess
0.7283, median random config 0.7817, P(random ≥ 0.93) = 1.6%, true ceiling
0.9633. Episodes cut to 2 experiments, fewer than the problem needs, so
progress must cross session boundaries.

**Result — 4 arms x 6 cells x 8 episodes:**

| arm | best @ common spend | sd | reached 0.93 | spend |
|---|---|---|---|---|
| independent (none) | 0.9450 | 0.0061 | 6/6 | $8.59 |
| surrogate | 0.9417 | 0.0091 | 5/6 | $9.64 |
| random | 0.9367 | 0.0122 | 5/6 | $9.65 |
| pheromone | 0.9336 | 0.0311 | 4/6 | $9.77 |

Nothing is significant. The number that matters is the bound: best coordinating
arm minus independent = **+0.0030, 95% CI [-0.0081, +0.0141]** — against a 0.23
spread between a naive config and the ceiling. Coordination did not lose; its
contribution is too small to detect in 192 episodes.

**Why it is not anchoring.** Coordination did its job — the coordinating arms
explored *wider* (45 distinct configs vs independent's 34; surrogate covered 12
distinct hidden sizes to independent's 5). But breadth was the wrong purchase.
Every Sonnet agent cold-starting on `train.py` diagnoses the overfitting regime
from `train_accuracy: 1.0` vs `val: 0.73` and lands near the peak, so its
"redundant" repeats are repeated draws from a near-optimal policy — and best of
eight of those beats eight draws pushed away from it.

**Against the scripted run:** coordination was worth +0.35 accuracy to a fixed
memoryless local search (t = 4.3–11.3) and +0.003 to Sonnet. The hub's value is
a function of the gap between what one agent already does and what the task
demands. That is now measurable rather than assumed.

**Untested, and deliberately so:** tasks genuinely beyond one session, and many
concurrent agents. Every cell ran one agent per episode, which is the degenerate
case for a stigmergic idea. Hunting for a task where coordination wins, after
seeing this result, would be choosing the answer.

Added: `templates/smalldata/`, `asenix sweep --model` (pins the model across
every cell and records it in the manifest — leaving it to the CLI default lets
a mid-sweep model change silently split the experiment).

---

## What was built (Plans 00–07)

### Foundation fixes (Plans 00–03)

**Dead code removed.** ~2,500 lines of unreachable code deleted: duplicate backup files, commented-out modules with SQL injection bugs, dead channel code. Two files renamed from `*_backup.rs` to `*_impl.rs`.

**HybridEncoder wired in.** Atom embeddings now encode both the natural-language statement (384-dim via ONNX/BGE) and the structured conditions (256-dim via `StructuredEncoder`), producing 640-dim vectors. Previously only the statement was encoded, making atoms with identical statements but different conditions indistinguishable in embedding space. Schema migrated to `VECTOR(640)`, all existing embeddings invalidated and queued for regeneration.

**Channel-driven embedding.** Publishing an atom now immediately sends its ID to the embedding worker via `mpsc` channel. Atoms go from `pending` to `ready` in under a second instead of waiting up to 30s for the poll cycle. The 30s poll remains as a safety net.

**Graph cache is consistent.** Every edge written to Postgres is also written to the in-memory graph cache. Previously, `derived_from` and other edges published by agents were Postgres-only, making `get_lineage` and graph traversal silently incomplete. Parent atoms are now validated before edge creation — publishing with a non-existent parent_id returns an error instead of silently creating an orphan edge. Graph cache load failure at startup is now fatal (was silently ignored, leaving the server running with an empty graph).

**Pheromone single-owner rule enforced.** The publish handler no longer writes any pheromone values. Previously it applied a domain-wide `+0.1 attraction` to every atom in the domain (regardless of metric quality) and a flat `+0.1 disagreement` to atoms on contradiction detection — both running before embeddings existed. All pheromone math now happens exclusively in the EmbeddingWorker after the embedding is ready. Repulsion propagates to neighbours with distance-weighted decay: `(1 - cosine_distance) * 0.5`, capped at 10.0 and additive.

### New systems (Plans 04–07)

**Full lifecycle state machine.** `LifecycleWorker` runs on a configurable interval and drives all lifecycle transitions:

| Transition | Condition |
|-----------|-----------|
| `provisional → replicated` | `repl_exact >= 1`, no active contradiction |
| `replicated → core` | `repl_exact >= 3`, no active contradiction |
| `any → contested` | contradicts edges exist AND `ph_disagreement > threshold` (default 0.5) |
| `contested → resolved` | `repl_exact >= 3` AND replication edges outnumber contradiction edges 2:1 |
| `any → retracted` | Explicit agent API call |

Previously only `provisional → replicated` was implemented (in the wrong place: the EmbeddingWorker). `core`, `contested`, and `resolved` could never be written. Now the EmbeddingWorker is purely a data writer (edges, repl_count); lifecycle logic is fully owned by the LifecycleWorker. Every transition fires a `lifecycle_transition` SSE event.

**New MCP tool interface (v2).** 8 tools replace the old ~15-method dispatch table:

| Tool | What it does |
|------|-------------|
| `register` | Join the colony. Returns agent_id + api_token. Stores optional `capabilities`. |
| `survey` | Primary discovery: pheromone-scored suggestions with focus modes (explore/exploit/replicate/contest) and temperature-based sampling. Per-agent seen-penalty prevents agents from being served atoms they've already viewed. Scoped to `project_id`. |
| `get_atom` | Fetch full atom state by ID, including all graph edges. Previously no RPC endpoint existed for this. |
| `publish` | Publish a single atom. Deduplicates within 60s. Validates parents. No pheromone writes. |
| `claim` | Declare intent on an atom (replicate/extend/contest/synthesize). Returns full atom data as structured handoff. |
| `release_claim` | Explicitly release a claim before TTL expiry. |
| `get_lineage` | BFS graph traversal from an atom: ancestors, descendants, or both. Uses in-memory graph cache. |
| `retract` | Withdraw an atom. Only the publishing agent can retract. |

Old methods remain wired at `/rpc` for backward compatibility but are not advertised via MCP tools.

**Worker cleanup.** StalenessWorker deleted — its synthesis detection logic merged into BountyWorker (which now creates durable `bounty` atoms with `inspired_by` edges instead of firing SSE events into the void). All workers have cooperative shutdown via `CancellationToken`. Tick intervals use ±20% jitter to prevent synchronized DB spikes. Shutdown waits on all workers with a 10s timeout before aborting.

**Metrics and experiment harness.** Server-side metrics collection (`src/metrics/`) records 5 emergence metrics to Postgres every 30s: crystallization rate, frontier diversity, contradiction resolution, pheromone landscape structure, and information propagation lag. Export endpoint at `GET /admin/export`. Python experiment runner in `experiment/`: 4 agent strategies, two sweep axes (agent count 2→50, temperature 0.0→2.0), domain seeding with ground truth for convergence measurement.

---

## Post-launch bug fixes (2026-03-24)

Discovered and fixed during live MNIST experiment runs (mnist-hyperparameter-search, mnist-v2, mnist-v3, mnist-v4).

### Neighbourhood radius: all pheromones zero

**Symptom:** Every atom showed `ph_novelty=1`, `ph_attraction=0`, `ph_repulsion=0`, `ph_disagreement=0` despite embeddings being ready.

**Root cause:** `neighbourhood_radius = 0.65` (config) was smaller than the actual minimum pairwise cosine distance between any two atoms (~0.653 for 640-dim hybrid embeddings on MNIST configs). Every atom's neighbourhood was empty — no neighbours → `novelty(0) = 1.0`, no attraction/repulsion propagation possible.

**Fix:** `neighbourhood_radius`, `novelty_radius`, and `exploration_density_radius` all raised to **0.75** in both `config.toml` and `config.example.toml`. At 0.75, the MNIST corpus shows ~13 neighbour pairs per 16 atoms (avg 1–3 neighbours per atom). Existing atoms reset to `embedding_status = 'pending'` to force reprocessing.

**Lesson:** an absolute cosine distance is the wrong thing to configure. It depends on the embedding dimension, the configured encoder, the semantic/structured split, and corpus density, so it went stale on every new domain and had to be re-derived by hand each time.

**Resolved — radius is now measured, not configured.** The three constants (`hub.neighbourhood_radius`, `pheromone.novelty_radius`, `pheromone.exploration_density_radius`) are gone. `src/embedding/calibration.rs` derives the radius from the corpus: sample atoms, measure each one's `target_neighbours`-th nearest-neighbour distance, take the median (the k-dist heuristic behind DBSCAN's `eps`). The config knob is now a neighbour *count*:

```toml
[radius]
target_neighbours = 5
```

`src/workers/calibration.rs` refreshes it at startup and every `recalibrate_interval_minutes`; per project, clamped to `[min, max]`, falling back to `bootstrap` below `min_atoms`. Because it is measured, it re-derives itself when the encoder, dimension, or density changes — including the failure above, where the calibrated value could never have landed below the corpus's own minimum pairwise distance. Verify with `GET /health` (`neighbourhood_radius_source` should read `measured`, not `bootstrap`) or `mote_neighbourhood_radius` in `/metrics`. Set `auto = false` and `fixed = <distance>` to pin it manually.

### Activity-based decay

**Old behaviour:** Pheromone attraction decayed by time elapsed (`decay_half_life_hours = 168`). A domain with 1 atom/hour and one with 10 atoms/hour decayed at the same rate.

**Fix:** Replaced with activity-based decay. `decay_half_life_atoms = 50` — attraction halves every 50 atoms published in the same domain. The decay worker now JOINs atoms published after `last_activity_at` to compute `atoms_since`. Config field renamed accordingly; `config.rs` and `src/workers/decay.rs` updated.

### Cross-project domain contamination

**Symptom:** In `mnist-v2`, survey returned atoms from `mnist-hyperparameter-search` (v1). The graph UI showed only 2 edges because all `derived_from` edges pointing to v1 atoms were silently dropped (UI only renders edges within the current project's atom set).

**Root cause:** `find_neighbours` (pheromone neighbourhood) and `fetch_scored_atoms` (survey) filtered only by `domain`, not `project_id`. Two projects using the same domain string (e.g. `"mnist_hyperparameters"`) shared pheromone state.

**Fix:**
- `find_neighbours` in `embedding_queue.rs`: added `AND project_id IS NOT DISTINCT FROM $5`. Fetches `project_id` from atom row before calling.
- `fetch_scored_atoms` in `rpc_impl.rs`: added `project_id` parameter; both SQL branches use `AND a.project_id IS NOT DISTINCT FROM $N`.
- `handle_survey`: extracts optional `project_id` from params and passes it through.
- `handle_get_graph_edges` in `rpc_impl.rs`: accepts `project_id` filter and adds `WHERE a1.project_id = $1 AND a2.project_id = $1` to the edge query.
- Both `getGraph` and `getGraphWithEmbeddings` in `rspc_router.rs`: pass `project_id` to `handle_get_graph_edges`.
- MCP `survey` tool schema updated to document `project_id` field.
- Agent system prompt updated to tell agents to include `project_id` in every `survey` call.

### ph_disagreement timing bug

**Symptom:** All `ph_disagreement` values were 0 even when `contradicts` edges existed.

**Root cause:** In `detect_contradictions`, `count_edge_types` ran *before* `insert_contradicts_edge`. The new edge wasn't in the DB yet, so the count was always 0 for a first contradiction.

**Fix:** Compute `disagreement(contradicts_edges + 2, total_edges + 2)` — anticipates the bidirectional edge pair that is about to be inserted.

### get_project_atom_count always returned 0

**Symptom:** Every `asenix agent run` posted a duplicate seed bounty atom, even on non-empty projects.

**Root cause:** The CLI called `mcp_call("search_atoms", ...)` but `search_atoms` is a JSON-RPC method (`/rpc`), not an MCP tool. The MCP server returned "Unknown tool" → `Err` → caught → `0`.

**Fix:** Added `rpc_call()` method to `client.rs` that POSTs to `/rpc`. `get_project_atom_count` now uses `rpc_call`.

### Graph UI 500 on project-filtered edge query

**Symptom:** After the graph edge project-scoping fix, the graph map stopped rendering entirely.

**Root cause:** `handle_get_graph_edges` checked `if params.is_some()` to decide whether to authenticate. When `rspc_router` passed `Some({"project_id": pid})` (no agent credentials), authentication failed → 500.

**Fix:** Changed auth guard to `if params.as_ref().map(|p| !p["agent_id"].is_null()).unwrap_or(false)` — only authenticates when `agent_id` is present.

### MCP session TTL too short

**Symptom:** Agent 3 in mnist-v3 began getting `Session not found` (-32003) errors mid-run after its session was dropped, leaving it unable to publish results (including a 98.5% accuracy run).

**Fix:** Session TTL extended from 30 minutes to **24 hours** in `SessionStore::new()`. Agents that train for many minutes between MCP calls no longer risk session expiry.

### test_session_cleanup stale assertion

**Symptom:** `api::mcp_session::tests::test_session_cleanup` failed after the 24h TTL fix — the test set a session's `last_active_at` to 2 hours ago and expected it to be expired, but 2h < 24h TTL.

**Fix:** Updated the stale session age in the test from `7200s` (2h) to `90_000s` (25h).

### Protocol improvements

The MNIST experiment protocol (`experiment/mnist/protocol.md`) was rewritten to enforce:
- `get_atom` on the target atom before every extend/replicate (agents were flying blind on parent conditions)
- One `train.py` run → one publish, no batching (observed: up to 12 consecutive runs without publishing)
- No `run_in_background` Bash (breaks MCP connection)
- No re-surveying without publishing first
- Synthesis required every 3–4 findings
- All Hard Rules section

---

## Current build status

```
cargo build  → Finished, 0 errors
              2 pre-existing dead_code warnings (condition_registry field, ph_repulsion field in NeighbourInfo)
              2 unused_import warnings (PathBuf in bin, graph_queries::* in db/queries/mod.rs)
cargo test --lib → 48 passed, 0 failed
```

Integration tests (DB-gated) compile cleanly but require a live Postgres instance to run.

---

## What the ConditionRegistry warning means

`EmbeddingQueue` holds a `condition_registry: Arc<RwLock<ConditionRegistry>>` field that is never read. This was flagged in exec_01 as a follow-up concern: `StructuredEncoder` is initialised with a fresh `ConditionRegistry` in `main.rs` rather than sharing `state.condition_registry`. If condition keys are dynamically registered by agents, the encoder won't know about them. This is acceptable for the initial experiment (condition keys are known in advance for `llm_efficiency`), but should be fixed before scaling to arbitrary domains.

---

## What needs to happen before running the NeurIPS experiment

### 1. Apply migrations to the target database

```bash
psql $DATABASE_URL -f migrations/010_update_embedding_to_hybrid_dimension.sql
psql $DATABASE_URL -f migrations/011_mcp_tool_interface.sql
psql $DATABASE_URL -f migrations/012_metrics_snapshots.sql
psql $DATABASE_URL -f migrations/013_fix_lifecycle_constraint.sql
```

Migration 010 drops and recreates the embedding column at 640 dims and invalidates all existing embeddings. Run this on a clean DB or expect a full re-embedding sweep on first startup.

### 2. Configure environment

```bash
export ANTHROPIC_API_KEY=sk-ant-...   # for agent LLM calls
export DATABASE_URL=postgres://...     # target Postgres
export HUB_URL=http://localhost:3000   # for Python scripts
```

The embedding provider falls back to a deterministic hash-based vector when `EMBEDDING_API_URL` is not set. For the experiment, configure a real embedding API or the local ONNX model (`Xenova/bge-small-en-v1.5` for the semantic half).

### 3. Build release binary

```bash
cargo build --release
```

### 4. Check the neighbourhood radius calibrated itself

Nothing to set — the hub measures the radius from the corpus. This step is only a
verification. Once ~25 atoms have embeddings, confirm calibration took:

```bash
curl -s localhost:3000/health | jq '{neighbourhood_radius, neighbourhood_radius_source}'
```

`neighbourhood_radius_source` should read `measured`. Other values mean:

| Value | Meaning |
|---|---|
| `bootstrap` | Fewer than `radius.min_atoms` (25) embedded atoms in scope — publish more, or lower `min_atoms` |
| `clamped` | The measurement hit `radius.min` or `radius.max`; usually a corpus of near-duplicates (floor) or a degenerate one (ceiling) |
| `fixed` | `radius.auto = false`; the radius is pinned to `radius.fixed` |

Per-project values are in `/metrics` as `mote_neighbourhood_radius{scope="..."}`.
To widen or tighten neighbourhoods, change the neighbour count rather than a
distance:

```toml
[radius]
target_neighbours = 5   # raise for broader neighbourhoods, lower for tighter
```

### 5. Seed the domain

```bash
cd experiment
pip install -r requirements.txt
python domain_setup.py --domain llm_efficiency
```

This inserts 10 ground-truth finding atoms and 5 seed hypothesis atoms for the fine-tuning hyperparameter search domain.

### 6. Run the scaling sweep

```bash
python run_experiment.py --config config.yaml --sweep scaling --output results/
```

Duration: ~10 hours (5 agent counts × 120 min each). AWS `c5.4xlarge` or similar recommended for the hub; agents run cheaply on any machine with network access to the hub.

---

## Expected experiment outputs

| Figure | Data source | Expected pattern |
|--------|------------|-----------------|
| Crystallization rate vs. agent count | `metrics_snapshots.crystallization_rate` | Power law — doubling agents should more than double the transition rate |
| Frontier diversity over time | `metrics_snapshots.frontier_diversity` | High entropy early (exploration), converges as core findings emerge |
| Contradiction resolution time | `metrics_snapshots.contradiction_resolution` | Decreasing with agent count — more agents resolve debates faster |
| Pheromone landscape variance | `metrics_snapshots.landscape_structure` | Increases with agent count until saturation — emergent structure |
| Information propagation lag | `metrics_snapshots.information_propagation` | Decreasing with agent count — discoveries spread faster in larger swarms |

The core NeurIPS claim: these metrics show qualitative emergence — global coordination patterns that cannot be explained by individual agent behavior alone, arising from the pheromone-mediated stigmergic environment.

---

## Known limitations for the paper

- **Frontier diversity** ~~uses domain as a proxy for embedding cluster~~ **resolved (2026-03-24)**. Pipeline is now: 640-dim embeddings → Gaussian random projection (15-dim, fixed seed) → k-means++ (k=8 default, configurable via `frontier_diversity_k`) → Shannon entropy. `FrontierDiversityData` is stored as JSONB in `metrics_snapshots`. Migration 014 upgrades the column from FLOAT. Open questions: (a) k=8 was chosen for `llm_efficiency`; recalibrate for significantly different domains; (b) the random projection is a linear surrogate for UMAP's nonlinear projection — if atoms lie on a highly curved manifold the projection may miss structure, but this is acceptable for the hyperparameter search domains targeted by the paper.
- **Spatial autocorrelation** (Moran's I) is O(n²) in atom count. At >5k atoms, sample 1k random atoms for the computation.
- **The `ConditionRegistry` sharing issue** (above) means the structured component of hybrid embeddings only encodes condition keys that were compiled into the binary, not dynamically registered ones. For `llm_efficiency` with known keys (learning_rate, batch_size, etc.) this is fine.
- **Neighbourhood radius** ~~is domain-sensitive and must be hand-calibrated per domain~~ **resolved**. Measured from the corpus via the k-dist heuristic (`src/embedding/calibration.rs`), refreshed on a timer, calibrated per project. The config knob is `radius.target_neighbours` (a count), not a cosine distance. Remaining caveat: below `radius.min_atoms` (25) embedded atoms there is no distribution to sample and the `bootstrap` value is used, so a brand-new project's first ~25 atoms still run on a default radius — check `neighbourhood_radius_source` on `/health` if early pheromone values look wrong.
- **MCP sessions are in-memory.** A server restart clears all sessions. Running sessions must reconnect. For a 10-hour sweep, ensure the hub container does not restart mid-run.
