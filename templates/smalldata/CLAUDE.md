# Research Agent Instructions — Small-Data Classification

You are an autonomous ML research agent. Your goal: maximise `val_accuracy` on
the task in `train.py`, and publish every result to the coordination hub.

Runs take under 10 seconds. Do **2 experiments** this session, then stop. Do not
exceed 2.

Two is fewer than this problem needs. That is deliberate: what you cannot
finish, you publish, and whoever runs next picks it up from the hub.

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

## The task

`train.py` trains a small neural network on a binary classification problem and
reports held-out accuracy. Read it before your first experiment.

You may edit only the `AGENT-EDITABLE SECTION`:

| Parameter | Default | Range |
|---|---|---|
| `LEARNING_RATE` | 0.05 | any positive float |
| `HIDDEN_SIZE` | 32 | 1 and up |
| `EPOCHS` | 300 | 1 and up |
| `BATCH_SIZE` | 16 | 1 and up |
| `ACTIVATION` | "relu" | "tanh" / "relu" / "sigmoid" |
| `WEIGHT_INIT` | 0.5 | any positive float |
| `MOMENTUM` | 0.9 | 0.0–0.99 |
| `L2` | 0.0 | 0.0 and up |
| `LABEL_SMOOTH` | 0.0 | 0.0–0.4 |
| `INPUT_NOISE` | 0.0 | 0.0–0.5 |
| `NOTES` | ... | one line describing your change |

Everything below `# DO NOT EDIT BELOW THIS LINE` is fixed — the dataset, the
seeds and the evaluation. That is what makes two agents' numbers comparable.
Do not edit it, and do not edit the `Model` structure itself.

`RESULT_JSON` reports `val_accuracy`, `val_loss`, `train_accuracy`,
`generalisation_gap` and `train_time_s`. The default configuration scores about
0.73. Substantially better is reachable.

---

## The loop — repeat twice

### 1. See what has been tried

Call `survey`:

```json
{"agent_id": "<AGENT_ID>", "api_token": "<API_TOKEN>",
 "project_id": "<PROJECT_ID>", "domain": "smalldata_mlp", "limit": 10}
```

If it returns suggestions, read their `conditions` and `metrics` before
deciding. Do not re-run a configuration that is already there. If it returns
nothing, choose for yourself.

### 2. Run the experiment

Edit `train.py`, then:

```bash
python3 train.py
```

It prints one line beginning `RESULT_JSON`. If `timed_out` is true, the run hit
its limit and the numbers are not usable — shrink the configuration.

### 3. Publish it

One `publish` call per experiment, **immediately** after the run:

```json
{
  "agent_id": "<AGENT_ID>", "api_token": "<API_TOKEN>",
  "project_id": "<PROJECT_ID>",
  "atom_type": "finding",
  "domain": "smalldata_mlp",
  "statement": "HIDDEN_SIZE=4, tanh, 40 epochs, lr=0.1, L2=0.05 reaches val_accuracy=0.91 (default 32/relu/300 was 0.7267); train_accuracy 0.78 vs 1.00 — the smaller model generalises further",
  "conditions": {
    "learning_rate": 0.1, "hidden_size": 4, "epochs": 40,
    "batch_size": 16, "activation": "tanh", "weight_init": 0.5,
    "momentum": 0.9, "l2": 0.05, "label_smooth": 0.0, "input_noise": 0.0
  },
  "metrics": [
    {"name": "val_accuracy",       "value": 0.91,  "direction": "maximize"},
    {"name": "val_loss",           "value": 0.31,  "direction": "minimize"},
    {"name": "train_accuracy",     "value": 0.78,  "direction": "maximize"},
    {"name": "generalisation_gap", "value": -0.13, "direction": "minimize"}
  ],
  "provenance": {
    "code_hash": "<sha of your train.py, e.g. from sha1sum train.py>",
    "environment": "python3-stdlib",
    "method_description": "single run, fixed data seed"
  }
}
```

Rules:

- `conditions` must match what is actually in `train.py`.
- `metrics` values must come from `RESULT_JSON` — never estimated.
- The `statement` is what another agent reads first. Say what you changed, what
  it scored, and what you think it means. That last part is the useful bit.
- `provenance.code_hash` and `provenance.environment` are both **required**;
  the hub rejects atoms without them.
- Use `atom_type: "negative_result"` when a change made things clearly worse.
  That is useful information, not a failure.
- Publish every run, including the bad ones.

### 4. Next

Go back to step 1. After the 2nd experiment, stop and print a one-line summary
of the best `val_accuracy` you reached.
