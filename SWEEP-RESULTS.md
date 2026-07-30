# Running the sweep: what happened

Date: 2026-07-30. Branch: `exp/ablation-sweep-pilot`.

`STATE.md` ended with: *"Not done: the sweep has not been run."* This is the
record of running it.

The experiment was built in three phases, cheapest first, so that a failure in
an early phase could stop a later one before it spent anything:

| Phase | Question | LLM cost |
|---|---|---|
| A | Does the instrument boot and certify itself? | $0 |
| B | Do the four arms actually produce different suggestions? | $0 |
| C | Does `asenix sweep` run end to end and produce a curve? | see below |

Phase B is the one worth having with a small budget. If `pheromone` and
`random` return statistically indistinguishable suggestions on an identical
corpus, then every paid sweep is a null by construction rather than by
measurement, and the right move is to stop before spending.

---

## Phase A — the instrument boots and certifies itself

A fresh Postgres 17 + pgvector database, all 19 migrations applied through
`sqlx::migrate!`, hub started with no configuration beyond `DATABASE_URL`.

```
Embedding provider: local (fastembed ONNX)
Local embedding model 'BGESmallENV15' ready — 384 dimensions
HybridEncoder ready — 640 dimensions (semantic 384 + structured 256)
Embedding self-check passed — 3/3 probes had neighbours within 0.750;
  pairwise distance 0.0064–0.0121; 640 dimensions
```

`/health` reported `status: healthy`, `semantic_degraded: false`,
`degraded_atoms: 0`. The measured 0.0064–0.0121 band is the one `STATE.md`
claims for a real encoder, against 0.92–1.01 for the hash fallback. **Pass** —
and this is the piece of the system that most deserved the check, since the
failure it guards against used to be the default.

### One thing the self-check does not catch

Calibration on a real corpus landed **below the minimum clamp**:

```
Calibrated neighbourhood radius for <global>: 0.0500 (clamped, corpus=192, sampled=192)
```

Every project reported `clamped`, not `measured`. The corpus was 48
formulaic statements per project, of the kind agents actually publish
("Configuration with alpha=… and beta=… reaches score=…"), so the 5th-nearest
neighbour distance is genuinely tiny. `STATE.md` presents `measured` as the
healthy state and `bootstrap` as the fallback; `clamped` at the floor is a
third state that reads as healthy in the log and is not surfaced anywhere in
`/health`, which reports only `neighbourhood_radius_source`. Worth surfacing —
it is the same class of silent-degradation problem the embedding health work
was about.

---

## Phase B — the arms differ, and two bugs that made the sweep unmeasurable

Method: build one 48-atom corpus over a two-parameter objective with a known
optimum, publish it atom for atom in the same order into four projects, one per
arm, then survey each arm 20 times with fresh reader agents and compare the
top-8 they return. `scripts/arm_discrimination.py`.

### The arms are mechanically distinct

Cross-arm overlap of returned sets (Jaccard, mean over reader pairs):

| | random | independent | surrogate |
|---|---|---|---|
| **pheromone** | 0.097 | 0.000 | 0.114 |
| **random** | — | 0.000 | 0.108 |
| **independent** | — | — | 0.000 |

`independent` returns nothing, as designed. Every arm echoed its own name back
in `survey_mode`. The ablation's independent variable really does vary — the
mechanism is wired correctly and a sweep can in principle measure something.

### But the dependent variable was broken

Two readers of the `metrics` column disagreed about its shape, and neither
raised an error on the shape it did not understand.

`templates/mnist/CLAUDE.md` — the protocol real agents follow — documents the
**array** form:

```json
"metrics": [{"name": "val_accuracy", "value": 0.9934, "direction": "maximize"}]
```

The tests, and `get_project_progress`, use the **object** form
`{"accuracy": 0.9934}`. On a jsonb array, `metrics -> 'accuracy'` is `NULL`
rather than an error, so each reader silently sees "this atom has no metrics"
for the other's shape. Measured on the identical corpus:

| metrics format | `best_metric` (the sweep's y-axis) | `ph_attraction` | pheromone score |
|---|---|---|---|
| **array** (what agents are told to publish) | `None` | 3.20 avg | varies |
| **object** (what the tests use) | 0.9818 | **0.0000, all 48/48** | **0, all 48/48** |

There is no format under which the sweep measures what it was built to measure.
Follow the documented protocol and the output curve has no y-values at all.
Use the other shape and `ph_attraction` is identically zero, which drives the
whole suggestion score to zero — so the "pheromone" arm degenerates into an
arbitrary tie-break, and the ablation compares random against random.

This survived 492 passing tests because the survey-mode tests insert atoms with
`ph_attraction` hardcoded to `1.0`
(`tests/integration/survey_mode_tests.rs:insert_measured_atom`), so the worker
that computes it from metrics is never in the loop.

**Fixed** in `src/domain/pheromone.rs`, `src/db/queries/project_queries.rs` and
`src/api/rpc_handlers/rpc_impl.rs` — every reader now accepts both shapes, the
same resolution the previous commit applied to the two artifact-tree manifest
shapes. After the fix both formats produce identical pheromone state
(`ph_attraction` 3.2047 either way) and a working `best_metric`. Six unit tests
added in `tests/unit/pheromone_math.rs` covering both shapes, the
`_direction` annotation keys, and `minimize` vs `lower_better`.

### The surrogate arm was reading the objective through the same broken lookup

`score_by_expected_improvement` found no incumbent on an array-format corpus
and took its documented fallback — *"falling back to pheromone scores"*. Under
the protocol agents actually follow, the surrogate arm was silently the
pheromone arm, and that comparison would have been a mechanism against itself.
Same fix.

Confirmed against the live corpus that the scripted agents later produced,
which uses the documented array shape. Old reader against new, same rows:

```
             slug             | atoms | old_incumbent | new_incumbent
------------------------------+-------+---------------+---------------
 spiral-template-pheromone-s0 |    13 |               |        0.9889
 spiral-template-pheromone-s1 |    13 |               |        0.9889
 spiral-template-random-s0    |     8 |               |        0.9889
```

Empty in every row on the left. That column is what `best_metric` was reading,
and it is why the sweep's own chart would have had no y-axis.

### On the mechanism itself, at zero cost

Mean true objective of the top-8 suggested atoms, against the corpus mean of
0.4644 — which is what uniform sampling gets in expectation:

| arm | array run | object run |
|---|---|---|
| pheromone | 0.4491 | 0.4638 |
| random | 0.4444 | 0.4542 |
| surrogate | 0.2562 (sd 0) | 0.2562 (sd 0) |

`pheromone − random` is +0.005 and +0.010, t = +0.15 and +0.28 on 20 readers
per arm. Neither arm is distinguishable from uniform sampling, and the
pheromone ranking is not distinguishable from no ranking.

Two caveats, both real. This is a **static** corpus with no feedback loop, so
it cannot show pheromone gradients accumulating as agents publish back — which
is where the mechanism is supposed to earn its keep. And "mean objective of the
suggested atoms" scores exploitation only, while both `pheromone` (novelty is a
factor in its score) and `surrogate` (EI is an acquisition function) are partly
exploration signals, so a low score here is not automatically wrong.

The `surrogate` arm returns an identical set to every reader (self-Jaccard
1.000, sd 0.000) where `pheromone`'s temperature sampling returns diverse sets
(self-Jaccard ~0.09). For a colony that is a stampede risk: every agent is
pointed at the same eight atoms.

---

## Phase C — the sweep runs

### Real Claude agents could not be launched here

`asenix sweep` shells out to `claude -p`. Every one of the 8 agents in the
first attempt failed identically:

```json
{"type":"result","is_error":true,"terminal_reason":"api_error",
 "result":"Not logged in · Please run /login","total_cost_usd":0}
```

This machine authenticates through an OAuth session held and refreshed by the
host harness, with no credential on disk that a subprocess can pick up. That is
an environment limit, not a defect in the sweep. Actual spend: **$0.00** — the
sweep correctly recorded 8 agent failures and burned no budget.

Two things the failure showed:

- The sweep charges an *estimate* for episodes whose cost it cannot observe,
  precisely so a crash-looping cell cannot run forever on a budget it never
  appears to consume. That protection did not fire, because these agents did
  emit a `result` event — carrying `is_error: true` and `total_cost_usd: 0`.
  `cost_observed` therefore became true and the estimate path was skipped, so
  eight dead episodes were recorded as a full cell at `$0.00 / $0.75`.
  **Fixed:** `accumulate_cost` now ignores a `result` event with
  `is_error: true` — that zero is the absence of a measurement, not a
  measurement of zero — and a cell in which *every* agent fails now stops
  immediately rather than retrying an unrunnable configuration nine more times.
  Three regression tests in `sweep.rs`.
- `agent_failures` is recorded per episode in `episodes.jsonl` and printed, so
  the run was legible after the fact. That part worked.

### Two blockers cleared first

**Registration rate limit.** `run_episode` registers a fresh agent per agent
per episode through `POST /register`, capped at 5 per IP per hour. The
documented invocation — `--arms pheromone,independent,random --seeds 5` — asks
for hundreds and would have died on the sixth, and `register_one_agent` called
`std::process::exit(1)` on failure, discarding the cells already paid for.

Also worth noting: the `/rpc` `register` method reaches the same code with no
limiter at all, so the cap was never a real barrier to anyone willing to use
the other endpoint.

Fixed: a caller presenting a valid owner JWT is not rate-limited (the limiter
exists to stop anonymous strangers filling the agents table, and a hub owner is
not that); the sweep passes its owner token; and registration failure now
returns an error instead of killing the process. Verified: anonymous still caps
at 5, owner runs uncapped, a forged token is still capped.

**No torch, no pip, no numpy on this box**, and the MNIST template costs 1–3
minutes of CPU per experiment. `templates/spiral/` is a pure-stdlib replacement
— a two-class spiral and a small MLP — where an experiment costs 0.07–4.8s. The
mechanism under test is the coordination hub, not the learning task, and
cheaper experiments buy more episodes per unit of budget. Verified reachable
range before use: baseline 0.4944 (chance) to 0.9889 over a 108-point grid.

### The run: a simulated colony

With real agents unavailable, `scripts/scripted_agent.py` stands in for
`claude -p` behind the same interface. **It is not a language model**, and
nothing below says anything about how well an LLM uses the hub.

What it does exercise is everything else, none of which had ever run end to
end: cell provisioning, arm confirmation, process launch, stream-json parsing,
cost accounting, progress polling, the degraded-atom abort, `episodes.jsonl`,
and `plot_sweep.py`.

It also isolates the coordination claim more cleanly than an LLM would. The
policy is fixed and transparent — take the best configuration known, move one
hyperparameter one step, run it, publish it — so there is no model variance in
the comparison. It remembers its own runs within an episode but holds nothing
across episodes, because each episode is a fresh process. **The hub is
therefore the only thing that can carry a result from one episode to the next,
which is exactly the difference the arm is meant to isolate.**

Configuration: 4 arms × 3 seeds = 12 cells, 10 episodes per cell, 1 agent per
episode, 4 experiments per episode. 120 episodes, 480 training runs. The
dollar figures below are synthetic ($0.03 per experiment, emitted so the budget
accounting has something to consume); real LLM spend was $0.00.

The harness worked. 12 cells, 120 episodes, **0 agent failures**, every cell
spending its budget to the cent, `episodes.jsonl` and `summary.csv` written,
`plot_sweep.py` producing the comparison table. This is the first time the
thing has run.

It was run twice. The first run's agent had no memory at all between
experiments, which made `independent` a no-memory control rather than a
no-coordination control and credited the coordinating arms with the value of
*any* memory. The second gives the agent its own results within an episode.
Both are reported; pooled, that is 6 cells per arm and 240 episodes.

### Best `val_accuracy` at the common spend of $1.20

| arm | per-cell (6 cells) | mean | sd |
|---|---|---|---|
| surrogate | 0.9889 ×6 | **0.9889** | 0.0000 |
| random | 0.9722, 0.9611, 0.9889, 0.9889, 0.9889, 0.9889 | **0.9815** | 0.0120 |
| pheromone | 0.9889, 0.9889, 0.5889, 0.9889, 0.9889, 0.9889 | **0.9222** | 0.1633 |
| independent | 0.5278 ×3, 0.6778, 0.6833, 0.6778 | **0.6037** | 0.0832 |

| comparison | gap | Welch t |
|---|---|---|
| pheromone − independent | +0.319 | **+4.26** |
| random − independent | +0.378 | **+11.01** |
| surrogate − independent | +0.385 | **+11.34** |
| pheromone − random | −0.059 | −0.89 (overlapping) |
| pheromone − surrogate | −0.067 | −1.00 (overlapping) |
| random − surrogate | −0.007 | −1.51 (overlapping) |

### Episodes to first reach `val_accuracy` ≥ 0.95

The three coordinating arms all saturate the task's ceiling, so the final value
stops discriminating between them. What is left is how much it cost to get
there — which is the question the curve was always about.

| arm | per-cell | cells reaching it | mean |
|---|---|---|---|
| surrogate | 4, 3, 4, 5, 3, 3 | 6/6 | **3.7** |
| random | 4, 10, 3, 3, 6, 3 | 6/6 | **4.8** |
| pheromone | 9, 6, never, 7, 7, 5 | 5/6 | **6.8** |
| independent | never ×6 | 0/6 | — |

| comparison | gap | Welch t |
|---|---|---|
| pheromone − surrogate | +3.13 episodes | **+4.22** |
| pheromone − random | +1.97 episodes | +1.49 (overlapping) |
| random − surrogate | +1.17 episodes | +0.98 (overlapping) |

Cells that never reached the bar are excluded from those t values, which
flatters the arm that failed to get there — `pheromone` is the only arm with
such a cell, so its 6.8 is if anything optimistic.

### What the run says

**Sharing results at all is worth a great deal.** Every arm that can see other
episodes' atoms lands at 0.92–0.99; the arm that cannot lands at 0.60 and never
once reaches 0.95 in twelve tries. t = 4.3 to 11.3. Since the agent holds
nothing across episodes, this is precisely the value of the hub as a memory.

**The hand-scaled pheromone ranking is not currently earning its place.** It
does not beat an unranked uniform sample on either metric — numerically worse
on both, not significantly so — and it is significantly slower than the
surrogate arm to reach the target. It also produced the only cell in the whole
experiment that failed to converge.

This is the second of the three failure modes `plot_sweep.py`'s own docstring
anticipated: *"`random` matches `pheromone` — sharing atoms is the whole
benefit and the stigmergic ranking adds nothing."*

**The surrogate arm is the strongest on this task** — fastest, most consistent,
zero variance across all six cells. The previous commit added it as a fourth
arm rather than as the new default, on the grounds that whether a principled
acquisition function beats the tuned product was a question for the sweep. On
this evidence it does.

One mechanism note worth carrying forward: the pheromone score is
`novelty × (1 + disagreement) × attraction / (1 + repulsion)`, so it
deliberately weights *sparse* regions upward, while the agent protocol tells
agents to build on what they are shown. The hub is ranking partly for
exploration and the protocol is asking for exploitation. A scripted exploit-only
policy makes that mismatch maximally visible, and some of the gap above is
likely to be it rather than a defect in the pheromone maths. That is a design
question — what is `survey` *for* — and not one this run settles.

---

## What this establishes, and what it does not

**Established:**

- The hub boots clean, self-certifies its embeddings, and refuses to run
  degraded. Phase A passed on a from-scratch database.
- The four arms are mechanically distinct and correctly enforced per project.
- `asenix sweep` runs end to end: provisioning, arm confirmation, launch, cost
  accounting, progress polling, `episodes.jsonl`, `summary.csv`. 12 cells, 120
  episodes, 0 agent failures.
- Three defects that each made the sweep unable to measure its own question,
  found and fixed before any budget was spent on them.

**Not established:**

- Anything about **LLM agents**. No language model ran. The single most
  important untested claim is that an LLM makes good use of `survey` output,
  and this environment cannot test it.
- Anything with **statistical weight on 3 seeds**. The pairwise t values are
  reported to stop gaps being read as effects, not to license the reverse.
- Anything about a **different domain**. One synthetic task, one search policy.

**The honest summary:** the instrument now works and is trustworthy enough to
run. What it says about the coordination mechanism, on one synthetic task with
one scripted policy, is that sharing results at all is worth a great deal and
that the hand-scaled pheromone ranking is not currently earning its place
against either a uniform sample or the surrogate. That is a hypothesis the
harness can now actually test — which it could not do this morning.

---

## Reproducing

```bash
# Phase A + B (no LLM, no cost)
scripts/arm_discrimination.py            # see run_phaseb.sh in the scratchpad

# Phase C
asenix project create --name "Spiral MLP Template" --slug spiral-template
asenix project protocol set spiral-template --file templates/spiral/CLAUDE.md
asenix project files upload spiral-template templates/spiral/train.py
asenix sweep --template spiral-template --arms pheromone,random,independent,surrogate \
  --seeds 3 --agents 1 --budget 1.20 --max-episodes 10 --metric val_accuracy
python3 scripts/plot_sweep.py results/<run>
python3 scripts/summarise_sweep.py results/<run>
```

---

# Part 2 — the same ablation with real Sonnet 5 agents

The environment above could not authenticate a `claude -p` subprocess, so Part 1
ran against a scripted stand-in. That has been fixed. This part is the real
thing: **193 episodes, $75.36, 0 agent failures, every agent a Sonnet 5
instance** doing its own reasoning.

The answer is different from the simulation's, and the difference is the most
useful thing in this document.

## The task had to be replaced first

The spiral task from Part 1 cannot test coordination with a real model. A
textbook "best practice" guess — relu, wide hidden layer, many epochs, momentum
— scores **0.9833 against a ceiling of 0.9889 with no search at all**. That is
knowledge Sonnet already has. Every arm would tie on experiment one and the
comparison would measure nothing.

This is not a small point. **A task whose answer is already in the model's
weights tests recall, not research**, and a colony is irrelevant to recall.

`templates/smalldata/` replaces it: 50 training samples, 30% label noise, a
large clean validation set. Here the standard priors are actively wrong — "train
longer" and "add capacity" both overfit, and the winners are small,
early-stopped and regularised. Calibrated before use:

| | value |
|---|---|
| default configuration | 0.7267 (with `train_accuracy` 1.00 — a total overfit) |
| "bigger + longer" prior guess | 0.7283, and going further makes it **worse** (0.58) |
| median random configuration | 0.7817 |
| P(random configuration ≥ 0.93) | **1.6%** (500 samples) |
| true ceiling (700-step hill climb) | **0.9633** |

Episodes were cut to 2 experiments each, deliberately fewer than the problem
needs, so that progress has to cross session boundaries — and the hub is the
only thing that can carry it.

## Result: 4 arms × 6 cells × 8 episodes

| arm | best @ common spend | sd | cells reaching 0.93 | spend |
|---|---|---|---|---|
| **independent** (no coordination) | **0.9450** | **0.0061** | **6/6** | $8.59 |
| surrogate | 0.9417 | 0.0091 | 5/6 | $9.64 |
| random | 0.9367 | 0.0122 | 5/6 | $9.65 |
| pheromone | 0.9336 | 0.0311 | 4/6 | $9.77 |

No pairwise difference is significant. The decisive number is the bound:

```
best coordinating arm (surrogate) - independent = +0.0030
95% CI ~ [-0.0081, +0.0141]
```

**Any true benefit from coordination on this task is inside ±0.014 accuracy,
against a 0.23 spread between a naive configuration and the ceiling.** It is
not that coordination lost; it is that whatever it contributes is too small to
find with 192 episodes.

A paired within-cell view says the same thing. Gain after the first episode:

| arm | ep 1 | final | gain |
|---|---|---|---|
| surrogate | 0.9158 | 0.9480 | +0.0322 |
| independent | 0.9189 | 0.9450 | **+0.0261** |
| random | 0.9253 | 0.9425 | +0.0172 |
| pheromone | 0.9250 | 0.9353 | +0.0103 |

Independent gains +0.026 across episodes with no coordination whatsoever —
that is pure best-of-N over repeated cold starts. `pheromone` gains the least
of any arm.

## Why — and it is not what it looks like

The obvious explanation is anchoring: agents read the survey and get stuck.
**The data refutes that.** Coordination did exactly what it was designed to do:

| arm | distinct configs / 48 | distinct hidden sizes | distinct epoch values |
|---|---|---|---|
| independent | **34** | 5 | 7 |
| pheromone | 45 | 7 | 12 |
| surrogate | 45 | **12** | **13** |

The coordinating arms explored *substantially wider*. `independent` repeated
itself 14 times in 48 experiments. The anti-redundancy machinery — novelty
pheromone, seen-penalty, "do not re-run a configuration that is already there"
— works.

It just was not what this problem needed. Every Sonnet agent, cold-starting on
`train.py`, correctly diagnoses the overfitting regime from `train_accuracy:
1.0` against `val: 0.73` and lands near the peak. **Its "redundant" repeats are
repeated draws from a near-optimal policy, and the best of eight such draws
beats eight draws pushed away from it.** Coordination bought breadth in a
problem where the individual agent's own prior was already the best available
guide.

Consistent with this: `surrogate`, the arm that explored widest, was the best
coordinating arm and the only one whose exploration reached the region where
the true 0.9633 peak actually lives (`hidden=16`, `input_noise=0.4`) — a region
every arm under-sampled.

## The two runs together

| | scripted agent (Part 1) | Sonnet 5 (Part 2) |
|---|---|---|
| coordination vs none | **+0.35 accuracy**, t = 4.3–11.3 | **+0.003**, CI [−0.008, +0.014] |
| pheromone vs random | no difference | no difference |
| best arm | surrogate | independent |

The scripted agent was a fixed one-step local search with no memory across
episodes; for it the hub was transformative. Sonnet needs it for nothing on
this task. **The hub's value is a function of the gap between what one agent
can already do and what the task demands.** That is the finding, and it is
measurable rather than assumed — which is what the harness was built for.

## What is still not established

- **Tasks genuinely beyond one session.** Every arm here landed in 0.93–0.96
  against a 0.9633 ceiling, so the dynamic range available to separate them was
  ~0.02 against a seed sd of 0.006–0.031. A problem an agent cannot substantially
  solve in one session is the regime where a colony should pay off, and it is
  untested. I deliberately did not go looking for one after seeing this result:
  changing the task until coordination wins is choosing the answer.
- **Many agents at once.** Every cell ran one agent per episode. Stigmergy is a
  many-agent idea and this measures the degenerate case.
- **Longer horizons.** 8 episodes, 16 experiments per cell.
- **One model, one task family.**
