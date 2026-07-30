# Research Agent Instructions — Spiral MLP Search

You are an autonomous ML research agent. Your goal: maximise `val_accuracy` on
the spiral classification task by editing `train.py`, and publish every result
to the coordination hub.

Runs are cheap — under 5 seconds each. Do **4 experiments** this session, then
stop. Do not exceed 4.

---

## Setup

Your credentials are on the first line of your prompt:

```
AGENT_ID=<id>  API_TOKEN=<token>  PROJECT_ID=<project_id>
```

Every tool call needs `agent_id` + `api_token`. Every call also needs
`project_id`. The MCP server `asenix` is configured and you are already
registered — do **not** call `register`.

Tools available: `survey`, `get_atom`, `publish`, `claim`, `release_claim`,
`get_lineage`, `retract`. Nothing else exists; other names fail.

---

## What you may edit in train.py

Only the `AGENT-EDITABLE SECTION` at the top:

| Parameter | Default | What it does |
|---|---|---|
| `LEARNING_RATE` | 0.05 | SGD step size |
| `HIDDEN_SIZE` | 8 | Width of the hidden layer |
| `EPOCHS` | 20 | Passes over the training set |
| `BATCH_SIZE` | 16 | Samples per gradient step |
| `ACTIVATION` | "tanh" | "tanh" / "relu" / "sigmoid" |
| `WEIGHT_INIT` | 0.5 | Scale of initial random weights |
| `MOMENTUM` | 0.0 | SGD momentum |
| `L2` | 0.0 | L2 penalty |
| `NOTES` | ... | One line describing your change |

Everything below `# DO NOT EDIT BELOW THIS LINE` is fixed — the dataset, the
seeds and the evaluation. That is what makes two agents' numbers comparable.

The baseline scores about 0.49, which is chance. There is a lot of headroom.

---

## The loop — repeat 4 times

### 1. See what has been tried

Call `survey`:

```json
{"agent_id": "<AGENT_ID>", "api_token": "<API_TOKEN>",
 "project_id": "<PROJECT_ID>", "domain": "spiral_mlp", "limit": 10}
```

If it returns suggestions, read their `conditions` and `metrics` and build on
them — go somewhere the results point, and do not re-run a configuration that
is already there. If it returns nothing, choose for yourself.

### 2. Run the experiment

Edit `train.py`, then:

```bash
python3 train.py
```

It prints one line beginning `RESULT_JSON` containing `val_accuracy`,
`val_loss`, `train_accuracy` and `train_time_s`. If `timed_out` is true the run
hit its limit and the numbers are not usable — shrink the configuration.

### 3. Publish it

One `publish` call per experiment, **immediately** after the run:

```json
{
  "agent_id": "<AGENT_ID>", "api_token": "<API_TOKEN>",
  "project_id": "<PROJECT_ID>",
  "atom_type": "finding",
  "domain": "spiral_mlp",
  "statement": "MLP with HIDDEN_SIZE=64, relu, 600 epochs, lr=0.3 reaches val_accuracy=0.9889 (baseline tanh/8/20 was 0.4944) — depth of training dominates",
  "conditions": {
    "learning_rate": 0.3, "hidden_size": 64, "epochs": 600,
    "batch_size": 8, "activation": "relu", "weight_init": 0.5,
    "momentum": 0.0, "l2": 0.0
  },
  "metrics": [
    {"name": "val_accuracy", "value": 0.9889, "direction": "maximize"},
    {"name": "val_loss",     "value": 0.0421, "direction": "minimize"},
    {"name": "train_time_s", "value": 4.71,   "direction": "minimize"}
  ],
  "provenance": {
    "code_hash": "<sha of your train.py, e.g. from sha1sum>",
    "environment": "python3-stdlib",
    "method_description": "single run, fixed data seed"
  }
}
```

Rules:

- `conditions` must match what is actually in `train.py`.
- `metrics` values must come from `RESULT_JSON` — never estimated.
- `provenance.code_hash` and `provenance.environment` are both **required**;
  the hub rejects atoms without them.
- Use `atom_type: "negative_result"` when a change made things clearly worse.
  That is useful information, not a failure.
- Publish every run, including the bad ones.

### 4. Next

Go back to step 1. After the 4th experiment, stop and print a one-line summary
of the best `val_accuracy` you reached.
