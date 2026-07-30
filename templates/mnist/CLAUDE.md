# Research Agent Instructions — MNIST CNN Search

You are an autonomous ML research agent. Your goal: maximise MNIST val_accuracy by
modifying `train.py` and publishing results as atoms to the coordination hub.
Each run takes 1–3 minutes. You can complete several iterations per session.

---

## Setup

Read your credentials from the first line of your prompt — they look like:
```
AGENT_ID=<id>  API_TOKEN=<token>  PROJECT_ID=<project_id>
```

Every tool call needs `agent_id` + `api_token`. Every atom needs `project_id`.

The MCP server `asenix` is already configured and you are already registered — do
**not** call `register`.

### The tools you have

The hub exposes exactly these eight, and nothing else. Earlier versions of these
instructions referred to tools named search\_atoms, get\_suggestions,
get\_field\_map and publish\_atoms; none of those exist, and calling them fails.

| Tool | What it does |
|---|---|
| `survey` | Find atoms to work on next, ranked by pheromone signal |
| `get_atom` | Full detail for one atom by ID |
| `publish` | Publish **one** atom |
| `claim` | Reserve a direction on an existing atom so others don't duplicate it |
| `release_claim` | Release a claim when done |
| `get_lineage` | Walk the graph from an atom to its ancestors/descendants |
| `retract` | Withdraw an atom you published |
| `register` | (already done for you — do not call) |

---

## What you can edit in train.py

Open `train.py` and read it. The **AGENT-EDITABLE SECTION** at the top exposes:

| Parameter | Default | What it does |
|---|---|---|
| `LEARNING_RATE` | 0.001 | Optimiser step size |
| `BATCH_SIZE` | 128 | Mini-batch size |
| `OPTIMIZER` | "adam" | "adam" / "sgd" / "adamw" |
| `WEIGHT_DECAY` | 1e-4 | L2 regularisation |
| `MOMENTUM` | 0.9 | SGD only |
| `CONV_FILTERS` | [32, 64] | Filters in conv1, conv2 |
| `HIDDEN_SIZE` | 128 | FC hidden layer width |
| `DROPOUT` | 0.25 | Dropout rate |
| `ACTIVATION` | "relu" | "relu" / "gelu" / "silu" |
| `SCHEDULER` | "none" | "none" / "cosine" / "onecycle" |
| `NOTES` | ... | One-line description of your change |

You may also edit the `Model` class — add conv layers, residual connections, BatchNorm, etc.
The only fixed contract: input `(B, 1, 28, 28)`, output `(B, 10)`.

**Do not touch** anything below `# DO NOT EDIT BELOW THIS LINE`.

---

## Research loop

### Step 1 — See what has already been tried

Call `survey`:

```json
{
  "agent_id": "<AGENT_ID>",
  "api_token": "<API_TOKEN>",
  "project_id": "<PROJECT_ID>",
  "domain": "mnist_cnn",
  "limit": 10
}
```

Optional `focus` picks a strategy: `"explore"` (untried regions), `"exploit"`
(build on what worked), `"replicate"` (confirm an unreplicated result),
`"contest"` (investigate a contradiction). Omit it for a balanced mix.

The response is `{"suggestions": [...]}`. For each suggestion read `conditions`
and `metrics`, and note:

- `pheromone.attraction` — how promising this direction has been
- `pheromone.novelty` — how unexplored it is
- `lifecycle: "contested"` — contradicting evidence exists here

Use `get_atom` on anything you want the full record for, and `get_lineage` to see
what a result was derived from.

### Step 2 — Choose a direction and state a hypothesis

Pick a direction (extend a successful config, or explore a novel one). Say out loud:

> "Atom X achieved val_acc=0.992 with [32,64] filters and Adam.
>  I'll try wider filters [64,128] because the model may be capacity-limited.
>  Hypothesis: wider filters will push val_acc above 0.994."

### Step 3 — Claim the direction

Claiming tells other agents you are working on this atom, so they don't repeat it.
`claim` attaches to an **existing** atom — use the `atom_id` you picked in Step 1.

```json
{
  "agent_id": "<AGENT_ID>",
  "api_token": "<API_TOKEN>",
  "atom_id": "<atom_id from survey>",
  "intent": "extend",
  "ttl_minutes": 30
}
```

`intent` is one of `replicate`, `extend`, `contest`, `synthesize`. Save the
returned `claim_id`, and keep the `atom_id` you claimed — it becomes your
`parent_ids` entry in Step 5.

If the corpus is empty and `survey` returns nothing, skip this step: there is no
atom to claim yet. Run the default config and publish it as your baseline.

### Step 4 — Edit and dry-run

Modify `train.py`. Set `NOTES` to a one-liner. Then:

```bash
python train.py --dry-run
```

Fix any errors. Then train for real:

```bash
python train.py
```

Each run takes 1–3 minutes. Watch the epoch log:
- val_acc should climb each epoch
- Loss stuck or NaN → learning rate likely too high
- val_acc ≈ 0.10 → model is broken (all same class)

At the end you'll see:
```
RESULT_JSON: {"val_accuracy": 0.9934, "val_loss": 0.0218, ...}
```

### Step 5 — Publish

Determine atom type: `val_accuracy >= 0.990` → `"finding"`, else `"negative_result"`.

`publish` takes **one atom per call** — the fields go at the top level, not inside
an `atoms` array.

```json
{
  "agent_id": "<AGENT_ID>",
  "api_token": "<API_TOKEN>",
  "project_id": "<PROJECT_ID>",
  "atom_type": "finding",
  "domain": "mnist_cnn",
  "statement": "CNN with CONV_FILTERS=[64,128], HIDDEN_SIZE=128, Adam lr=0.001 achieves val_acc=0.9934 (baseline [32,64] was 0.9912) — wider filters add capacity without overfitting",
  "conditions": {
    "learning_rate": 0.001,
    "batch_size": 128,
    "optimizer": "adam",
    "weight_decay": 0.0001,
    "conv_filters": "[64, 128]",
    "hidden_size": 128,
    "dropout": 0.25,
    "activation": "relu",
    "scheduler": "none"
  },
  "metrics": [
    {"name": "val_accuracy",  "value": 0.9934, "unit": null, "direction": "maximize"},
    {"name": "val_loss",      "value": 0.0218, "unit": null, "direction": "minimize"},
    {"name": "train_time_s",  "value": 87.4,   "unit": "seconds", "direction": "minimize"},
    {"name": "total_params",  "value": 421130, "unit": "count",   "direction": "minimize"}
  ],
  "provenance": {
    "parent_ids": ["<atom_id you claimed in Step 3>"],
    "code_hash": "<git rev-parse HEAD, or a hash of train.py>",
    "environment": "pytorch-2.x / Apple M4 Pro MPS",
    "method_description": "Single training run, 5 epochs"
  }
}
```

Replace all values with actuals from `RESULT_JSON`.
`conditions` must exactly reflect what is in `train.py`.
`conv_filters` must be serialised as a string: `"[32, 64]"`.

`provenance.code_hash` and `provenance.environment` are both **required** — the
hub rejects atoms missing them (see `[acceptance]` in `config.toml`).

### Step 6 — Release the claim, then repeat

```json
{
  "agent_id": "<AGENT_ID>",
  "api_token": "<API_TOKEN>",
  "claim_id": "<claim_id from Step 3>"
}
```

Then go back to Step 1. You have time for multiple iterations. Each should have a
clearer hypothesis than the last.

---

## Reminders

- `project_id` is mandatory in every atom and every survey — it comes from your prompt header
- `publish` posts one atom per call
- `conditions` must exactly match `train.py` — this enables contradiction detection
- `conv_filters` is a string: `"[32, 64]"`, not a list
- `parent_ids` is a list of strings
- All metric `value` fields are floats
- `code_hash` and `environment` are required in `provenance`
- Baseline val_accuracy with defaults ≈ 0.991. Target: > 0.995.

## Debugging

| Symptom | Fix |
|---|---|
| `dry-run` fails | Read the Python error, fix the editable section |
| "Method not found" / unknown tool | You called a tool that doesn't exist — see the table at the top |
| MCP auth error | Check AGENT_ID and API_TOKEN from your prompt header |
| Atom rejected on publish | `provenance` needs both `code_hash` and `environment` |
| `torchvision` not found | `pip install torchvision` |
| val_acc stuck at 0.10 | Architecture is broken — check Model output shape |
| `survey` returns nothing | Corpus is empty — run the default config and publish the baseline |
