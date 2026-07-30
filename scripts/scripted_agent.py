#!/usr/bin/env python3
"""A scripted stand-in for `claude -p`, for running the ablation without an LLM.

WHAT THIS IS NOT: it is not a language model, and a sweep run against it does
not measure anything about how well an LLM uses the hub. Every result produced
this way must be labelled as a simulated colony.

WHAT IT IS FOR: everything in `asenix sweep` except the model — cell
provisioning, arm enforcement, process launch, stream-json parsing, cost
accounting, progress polling, the degraded-atom abort, episodes.jsonl and the
plot — is machinery that has never been exercised end to end. This drives all
of it, and it costs nothing to run, so the budget question stops being the
binding constraint.

It also isolates the coordination claim. The search policy below is fixed and
transparent, and it holds no state between episodes: each episode is a fresh
process, so the *only* memory available to it is what `survey` returns from the
hub. That makes the arm the single difference between a run that can build on
earlier episodes and one that must start cold every time.

Invoked exactly as the sweep invokes claude:

    claude --dangerously-skip-permissions --output-format stream-json --verbose
           --mcp-config <path> -p <prompt>

Credentials are read out of the prompt, as a real agent would read them.
"""

import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

DOMAIN = "spiral_mlp"
EXPERIMENTS_PER_EPISODE = int(os.environ.get("SCRIPTED_EXPERIMENTS", "4"))

# Dollars are synthetic. They exist so the sweep's budget accounting has
# something to consume; they are not a measurement of anything.
COST_PER_EXPERIMENT_USD = 0.03


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def rpc(hub, method, params):
    body = json.dumps({"jsonrpc": "2.0", "method": method,
                       "params": params, "id": 1}).encode()
    req = urllib.request.Request(f"{hub}/rpc", data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=60) as r:
        resp = json.loads(r.read().decode())
    if resp.get("error"):
        raise RuntimeError(f"{method}: {resp['error']}")
    return resp["result"]


# ── the search policy ─────────────────────────────────────────────────────────

GRID = {
    "learning_rate": [0.01, 0.05, 0.1, 0.3, 0.6, 1.0],
    "hidden_size":   [4, 8, 16, 24, 40, 64],
    "epochs":        [20, 50, 120, 250, 400, 600],
    "batch_size":    [8, 16, 32, 64],
    "activation":    ["tanh", "relu", "sigmoid"],
    "momentum":      [0.0, 0.5, 0.9],
}
BASELINE = {"learning_rate": 0.05, "hidden_size": 8, "epochs": 20,
            "batch_size": 16, "activation": "tanh", "momentum": 0.0}


def neighbour_of(conf, rng):
    """Move one hyperparameter one step along the grid.

    Deliberately local: the whole question is whether starting from a good
    configuration someone else found beats starting from the baseline, and a
    policy that jumps anywhere would answer a different question.
    """
    out = dict(conf)
    key = rng.choice(list(GRID))
    values = GRID[key]
    cur = out.get(key, BASELINE[key])
    if cur in values:
        i = values.index(cur)
        choices = [j for j in (i - 1, i + 1) if 0 <= j < len(values)]
        out[key] = values[rng.choice(choices)] if choices else values[0]
    else:
        out[key] = rng.choice(values)
    return out


def best_from_survey(suggestions):
    """The highest val_accuracy among suggested atoms, with its conditions.

    Reads both metric wire shapes, because both are in circulation.
    """
    best, best_conf = None, None
    for s in suggestions:
        m = s.get("metrics")
        val = None
        if isinstance(m, list):
            for e in m:
                if e.get("name") == "val_accuracy":
                    val = e.get("value")
        elif isinstance(m, dict):
            val = m.get("val_accuracy")
        if isinstance(val, (int, float)) and (best is None or val > best):
            conds = s.get("conditions") or {}
            if isinstance(conds, dict) and conds:
                best, best_conf = val, conds
    return best, best_conf


def run_training(workdir, conf):
    src = open(os.path.join(workdir, "train.py")).read()
    subs = {
        "LEARNING_RATE": conf["learning_rate"],
        "HIDDEN_SIZE": int(conf["hidden_size"]),
        "EPOCHS": int(conf["epochs"]),
        "BATCH_SIZE": int(conf["batch_size"]),
        "MOMENTUM": conf["momentum"],
    }
    for k, v in subs.items():
        src = re.sub(rf"^{k}(\s*)= .*$", f"{k}\\g<1>= {v}", src, count=1, flags=re.M)
    src = re.sub(r'^ACTIVATION(\s*)= ".*"$',
                 f'ACTIVATION\\g<1>= "{conf["activation"]}"', src, count=1, flags=re.M)
    path = os.path.join(workdir, "train_run.py")
    with open(path, "w") as f:
        f.write(src)
    out = subprocess.run([sys.executable, path], capture_output=True,
                         text=True, timeout=120).stdout
    if "RESULT_JSON " not in out:
        return None
    return json.loads(out.split("RESULT_JSON ", 1)[1].splitlines()[0])


def main():
    argv = sys.argv[1:]
    prompt = argv[argv.index("-p") + 1] if "-p" in argv else ""

    def grab(key):
        m = re.search(rf"{key}=(\S+)", prompt)
        return m.group(1) if m else None

    agent_id = grab("AGENT_ID")
    api_token = grab("API_TOKEN")
    project_id = grab("PROJECT_ID")
    m = re.search(r"Working directory: (\S+)", prompt)
    workdir = m.group(1) if m else os.getcwd()
    hub = os.environ.get("ASENIX_HUB", "http://localhost:3000")

    session = f"scripted-{agent_id}"
    emit({"type": "system", "subtype": "init", "cwd": workdir,
          "session_id": session, "tools": ["Bash", "Edit", "Read"]})

    if not (agent_id and api_token and project_id):
        emit({"type": "result", "subtype": "error", "is_error": True,
              "session_id": session, "total_cost_usd": 0,
              "result": "could not parse credentials from prompt"})
        return 1

    # Seeded per agent, so two agents in one episode do not walk in lockstep
    # while a rerun of the same cell stays reproducible.
    rng = random.Random(hash(agent_id) & 0xFFFFFFFF)
    spent = 0.0
    published = 0
    best_seen = None

    # What this process remembers of its own runs, within this episode only.
    #
    # Without it the `independent` arm cannot remember even the experiment it
    # ran a second ago, which is not a no-coordination control — it is a
    # no-memory-at-all control, and it would credit the coordinating arms with
    # the value of *any* memory rather than the value of *shared* memory. A real
    # agent obviously remembers its own session. Across episodes there is still
    # no memory for anyone: each episode is a fresh process, so the hub remains
    # the only thing that can carry a result from one episode to the next, and
    # that is the difference the arm is supposed to isolate.
    own_best_acc = None
    own_best_conf = None

    for _ in range(EXPERIMENTS_PER_EPISODE):
        # 1. survey — the hub is the only memory this process has
        suggestions = []
        try:
            r = rpc(hub, "survey", {"agent_id": agent_id, "api_token": api_token,
                                    "project_id": project_id, "domain": DOMAIN,
                                    "limit": 10})
            suggestions = r.get("suggestions", [])
        except Exception as e:
            emit({"type": "assistant", "session_id": session,
                  "message": {"content": [{"type": "text", "text": f"survey failed: {e}"}]}})

        val, conf = best_from_survey(suggestions)

        # Start from whichever is better: what the colony knows, or what this
        # episode has already found for itself.
        if own_best_acc is not None and (val is None or own_best_acc > val):
            val, conf = own_best_acc, own_best_conf

        start = dict(conf) if conf else dict(BASELINE)
        for k, v in BASELINE.items():
            start.setdefault(k, v)
        candidate = neighbour_of(start, rng)

        emit({"type": "assistant", "session_id": session, "message": {"content": [
            {"type": "text",
             "text": f"survey returned {len(suggestions)} atom(s); "
                     f"best known val_accuracy={val}; trying {candidate}"}]}})

        # 2. run it
        try:
            result = run_training(workdir, candidate)
        except Exception as e:
            emit({"type": "assistant", "session_id": session,
                  "message": {"content": [{"type": "text", "text": f"run failed: {e}"}]}})
            continue
        if not result:
            continue

        acc = result["val_accuracy"]
        best_seen = acc if best_seen is None else max(best_seen, acc)
        improved = val is None or acc > val
        if own_best_acc is None or acc > own_best_acc:
            own_best_acc, own_best_conf = acc, dict(candidate)

        # 3. publish it
        try:
            rpc(hub, "publish", {
                "agent_id": agent_id, "api_token": api_token,
                "project_id": project_id,
                "atom_type": "finding" if improved else "negative_result",
                "domain": DOMAIN,
                "statement": (
                    f"MLP with hidden_size={candidate['hidden_size']}, "
                    f"{candidate['activation']}, epochs={candidate['epochs']}, "
                    f"lr={candidate['learning_rate']}, batch_size={candidate['batch_size']}, "
                    f"momentum={candidate['momentum']} reaches "
                    f"val_accuracy={acc} on the spiral task"
                ),
                "conditions": candidate,
                "metrics": [
                    {"name": "val_accuracy", "value": acc, "direction": "maximize"},
                    {"name": "val_loss", "value": result["val_loss"], "direction": "minimize"},
                    {"name": "train_time_s", "value": result["train_time_s"],
                     "direction": "minimize"},
                ],
                "provenance": {
                    "code_hash": f"spiral-{abs(hash(json.dumps(candidate, sort_keys=True))):x}"[:16],
                    "environment": "python3-stdlib",
                    "method_description": "single run, fixed data seed, scripted local search",
                },
            })
            published += 1
        except Exception as e:
            emit({"type": "assistant", "session_id": session,
                  "message": {"content": [{"type": "text", "text": f"publish failed: {e}"}]}})

        spent += COST_PER_EXPERIMENT_USD
        time.sleep(0.4)   # let the embedding worker keep up

    emit({"type": "result", "subtype": "success", "is_error": False,
          "session_id": session,
          "total_cost_usd": round(spent, 4),
          "usage": {"input_tokens": 1200 * EXPERIMENTS_PER_EPISODE,
                    "output_tokens": 300 * EXPERIMENTS_PER_EPISODE,
                    "cache_read_input_tokens": 0,
                    "cache_creation_input_tokens": 0},
          "result": f"published {published} atom(s); best val_accuracy this episode {best_seen}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
