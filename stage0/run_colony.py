"""Run scripted, memoryless colonies against a real stage-0 hub.

One colony run = one fresh project (objective `score`, maximise) in one arm
(`random`, `leaderboard` or `pheromone`): 16 ants x 25 rounds.

Each round, ants act one after another under a freshly registered identity:
survey (limit 10, no focus, temperature from --temperature, seed derived from
run seed, round and ant), choose a parent with the policy, claim it. Then all
16 children are evaluated and published, claims released, and the runner
waits until the project reports nothing pending. An empty survey gives a
uniformly random configuration, so round 1 is identical across arms for the
same world and run seed. The parent-choice and mutation code is identical in
every arm; only the hub's survey differs.

Usage:
  python3 stage0/run_colony.py batch --config config.stage0.toml \\
      --cells deceptive:0:random:mixed:1 deceptive:0:pheromone:mixed:1 \\
      --determinism deceptive:0:pheromone:mixed:1 --out results/stage0/smoke
"""

import argparse
import hashlib
import json
import os
import random
import statistics
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import encoding as E  # noqa: E402
import hubctl  # noqa: E402
import world as W  # noqa: E402

ANTS = 16
ROUNDS = 25
SURVEY_LIMIT = 10
ARMS = ("random", "leaderboard", "pheromone")
POLICIES = ("mixed", "greedy", "follow")
FROZEN_FILE = os.path.join(hubctl.ROOT, "results", "stage0", "world_frozen.json")


def require_frozen_world():
    """No hub arm may run before the world parameters are frozen."""
    if W.FROZEN_PARAMS is None or not os.path.exists(FROZEN_FILE):
        sys.exit("world parameters are not frozen; run stage0/calibrate_world.py --freeze first")
    with open(FROZEN_FILE) as f:
        frozen = json.load(f)
    if frozen["params_hash"] != W.params_hash(W.FROZEN_PARAMS):
        sys.exit("world.FROZEN_PARAMS does not match results/stage0/world_frozen.json")
    return frozen["params_hash"]


def derived_seed(*parts):
    h = hashlib.sha256(":".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:8], "big") >> 1  # fits in a signed 64-bit integer


def config_str(config):
    return "".join(str(l) for l in config)


def suggestion_score(s):
    m = s["metrics"]
    if isinstance(m, list):
        return next(x["value"] for x in m if x["name"] == E.OBJECTIVE)
    return m[E.OBJECTIVE]


def choose_parent(policy, suggestions, rng):
    """Identical in every arm. Best = highest reported score, first on ties."""
    best = max(range(len(suggestions)), key=lambda i: (suggestion_score(suggestions[i]), -i))
    if policy == "greedy":
        return suggestions[best]
    if policy == "follow":
        return suggestions[rng.randrange(len(suggestions))]
    # mixed
    if rng.random() < 0.7:
        return suggestions[best]
    return suggestions[rng.randrange(len(suggestions))]


def distribution(xs):
    if not xs:
        return None
    xs = sorted(xs)
    q = lambda f: xs[min(len(xs) - 1, int(f * (len(xs) - 1) + 0.5))]  # noqa: E731
    return {"min": xs[0], "p25": q(0.25), "median": statistics.median(xs), "p75": q(0.75), "max": xs[-1]}


def round_diagnostics(hub, project_id, arm, temperature, run_seed, rnd, state):
    ready = [a for a in state["atoms"] if a["embedding_status"] == "ready"]
    counts = [round(1.0 / a["pheromone"]["novelty"] - 1.0) for a in ready if a["pheromone"]["novelty"] > 0]
    rep = [a["pheromone"]["repulsion"] for a in ready]
    diag = {
        "kind": "round",
        "round": rnd,
        "atoms": state["atom_count"],
        "radius": state["radius"]["radius"],
        "radius_source": state["radius"]["source"],
        "radius_corpus": state["radius"]["corpus_size"],
        "neighbour_counts": distribution(counts),
        "share_attraction_nonzero": sum(a["pheromone"]["attraction"] > 0 for a in ready) / max(1, len(ready)),
        "repulsion": {
            "share_nonzero": sum(r > 0 for r in rep) / max(1, len(rep)),
            "mean": statistics.fmean(rep) if rep else 0.0,
            "max": max(rep) if rep else 0.0,
        },
    }
    if arm == "pheromone":
        agent, token = hub.register(f"diag-r{rnd}")
        s = hub.rpc("survey", {
            "agent_id": agent, "api_token": token, "domain": E.DOMAIN, "project_id": project_id,
            "limit": 100_000, "temperature": temperature, "seed": derived_seed(run_seed, rnd, "diag"),
        })
        probs = [x["probability"] for x in s["suggestions"] if x["probability"]]
        diag["draw_probability"] = {
            "candidates": s["candidate_count"],
            "returned": len(probs),
            "top_bottom_ratio": (max(probs) / min(probs)) if probs else None,
            "max": max(probs) if probs else None,
            "min": min(probs) if probs else None,
        }
    return diag


def run_colony(hub, family, world_seed, arm, policy, run_seed, temperature, log_path, params_hash, tag=""):
    """One colony run. Returns the evaluation sequence for the determinism check."""
    assert arm in ARMS and policy in POLICIES
    world = W.make_world(family, world_seed)
    slug = f"s0-{family}-w{world_seed}-{arm}-{policy}-s{run_seed}-{uuid.uuid4().hex[:8]}{tag}"
    project_id = hub.owner_post("/projects", {"name": slug, "slug": slug})["project_id"]
    hub.owner_put(f"/projects/{project_id}/survey-mode", {"survey_mode": arm})
    assert hub.get(f"/projects/{project_id}/survey-mode")["survey_mode"] == arm
    hub.owner_put(f"/projects/{project_id}/objective", {"objective_metric": E.OBJECTIVE, "objective_goal": "maximize"})

    seen = set()
    sequence = []
    t0 = time.time()
    with open(log_path, "w") as log:
        def emit(rec):
            log.write(json.dumps(rec) + "\n")

        emit({"kind": "run_start", "family": family, "world_seed": world_seed, "arm": arm, "policy": policy,
              "run_seed": run_seed, "temperature": temperature, "project_id": project_id,
              "params_hash": params_hash, "world": world.describe(), "ants": ANTS, "rounds": ROUNDS})

        for rnd in range(1, ROUNDS + 1):
            pending = hub.atoms(project_id)["pending"]
            assert pending == 0, f"round {rnd} starts with {pending} pending atoms"

            # 1. Survey, choose, claim — one ant after another.
            plans = []
            for ant in range(ANTS):
                agent, token = hub.register(f"ant-{rnd}-{ant}")
                rng = random.Random(derived_seed(run_seed, rnd, ant, "ant"))
                resp = hub.rpc("survey", {
                    "agent_id": agent, "api_token": token, "domain": E.DOMAIN, "project_id": project_id,
                    "limit": SURVEY_LIMIT, "temperature": temperature,
                    "seed": derived_seed(run_seed, rnd, ant, "survey"),
                })
                assert resp["survey_mode"] == arm, f"arm echo {resp['survey_mode']} != {arm}"
                suggestions = resp["suggestions"]
                plan = {"ant": ant, "agent": agent, "token": token, "n_suggestions": len(suggestions),
                        "parent_id": None, "parent_config": None, "parent_score": None, "claim_id": None,
                        "parent_probability": None}
                if not suggestions:
                    plan["child"] = world.random_config(rng)
                else:
                    parent = choose_parent(policy, suggestions, rng)
                    pconf = E.decode(parent["conditions"])
                    claim = hub.rpc("claim", {"agent_id": agent, "api_token": token, "atom_id": parent["atom_id"],
                                              "intent": "extend", "ttl_minutes": 60})
                    plan.update(parent_id=parent["atom_id"], parent_config=pconf,
                                parent_score=suggestion_score(parent), claim_id=claim["claim_id"],
                                parent_probability=parent.get("probability"))
                    plan["child"] = W.mutate(pconf, rng)
                plans.append(plan)

            # 2. Evaluate and publish every child, in ant order.
            for p in plans:
                child = p["child"]
                score = world.score(child)
                worse = p["parent_score"] is not None and score < 0.95 * p["parent_score"]
                atom_type = "negative_result" if worse else "finding"
                body = {
                    "agent_id": p["agent"], "api_token": p["token"], "atom_type": atom_type,
                    "domain": E.DOMAIN, "project_id": project_id, "statement": E.STATEMENT,
                    "conditions": E.encode(child),
                    "metrics": [{"name": E.OBJECTIVE, "value": score, "direction": "maximize"}],
                }
                if p["parent_id"]:
                    body["provenance"] = {"parent_ids": [p["parent_id"]]}
                res = hub.rpc("publish", body)
                assert not res.get("deduplicated"), f"publish was de-duplicated: {res}"
                duplicate = child in seen
                seen.add(child)
                rec = {
                    "kind": "evaluation", "round": rnd, "ant": p["ant"], "atom_id": res["atom_id"],
                    "parent_id": p["parent_id"],
                    "parent_config": config_str(p["parent_config"]) if p["parent_config"] else None,
                    "parent_score": p["parent_score"], "parent_probability": p["parent_probability"],
                    "n_suggestions": p["n_suggestions"],
                    "config": config_str(child), "score": score, "atom_type": atom_type,
                    "basin": world.basin(child), "dead_zone": world.in_dead_zone(child),
                    "duplicate": duplicate,
                }
                emit(rec)
                sequence.append((rnd, p["ant"], rec["parent_config"], rec["config"], round(score, 12), atom_type))

            # 3. Release claims, then wait for the hub to settle.
            for p in plans:
                if p["claim_id"]:
                    hub.rpc("release_claim", {"agent_id": p["agent"], "api_token": p["token"], "claim_id": p["claim_id"]})
            state = hub.wait_settled(project_id)
            emit(round_diagnostics(hub, project_id, arm, temperature, run_seed, rnd, state))

        emit({"kind": "run_end", "seconds": round(time.time() - t0, 2), "evaluations": len(sequence)})
    return sequence, time.time() - t0


def parse_cell(s):
    family, world_seed, arm, policy, run_seed = s.split(":")
    if arm not in ARMS or policy not in POLICIES or family not in ("deceptive", "smooth"):
        raise argparse.ArgumentTypeError(f"bad cell {s!r}")
    return family, int(world_seed), arm, policy, int(run_seed)


def cell_name(cell):
    family, world_seed, arm, policy, run_seed = cell
    return f"{family}-w{world_seed}-{arm}-{policy}-s{run_seed}"


def batch(args):
    params_hash = require_frozen_world()
    os.makedirs(args.out, exist_ok=True)
    hub_proc = hubctl.HubProcess(os.path.abspath(args.config), os.path.join(args.out, "hub.log"))
    if not args.no_reset:
        tables = hubctl.reset_sim_database()
        print(f"reset {len(tables)} tables in {hubctl.SIM_DB}")
    summary = {"config": args.config, "temperature": args.temperature, "params_hash": params_hash, "runs": []}
    with hub_proc:
        hub = hubctl.HubClient(hub_proc.url, hub_proc.env["OWNER_SECRET"])
        sequences = {}
        for cell in args.cells:
            name = cell_name(cell)
            seq, secs = run_colony(hub, *cell, args.temperature, os.path.join(args.out, name + ".jsonl"), params_hash)
            sequences[cell] = seq
            summary["runs"].append({"cell": name, "seconds": round(secs, 1)})
            print(f"{name}: {secs:.1f}s", flush=True)
        if args.determinism:
            cell = args.determinism
            if cell not in sequences:
                seq, secs = run_colony(hub, *cell, args.temperature,
                                       os.path.join(args.out, cell_name(cell) + ".jsonl"), params_hash)
                sequences[cell] = seq
                summary["runs"].append({"cell": cell_name(cell), "seconds": round(secs, 1)})
            seq2, secs = run_colony(hub, *cell, args.temperature,
                                    os.path.join(args.out, cell_name(cell) + "-repeat.jsonl"), params_hash, tag="-rep")
            first = sequences[cell]
            diverge = next((i for i, (a, b) in enumerate(zip(first, seq2)) if a != b), None)
            identical = first == seq2
            summary["determinism"] = {
                "cell": cell_name(cell), "identical": identical, "evaluations": len(first),
                "first_divergence_index": diverge if not identical else None,
                "first_divergence": [first[diverge], seq2[diverge]] if diverge is not None else None,
                "repeat_seconds": round(secs, 1),
            }
            print("determinism:", json.dumps(summary["determinism"]), flush=True)
    with open(os.path.join(args.out, "batch_summary.json"), "w") as f:
        json.dump(summary, f, indent=1)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("batch", help="start the hub, run cells back to back, stop the hub")
    b.add_argument("--config", default=os.path.join(hubctl.ROOT, "config.stage0.toml"))
    b.add_argument("--cells", nargs="+", type=parse_cell, required=True,
                   help="family:world_seed:arm:policy:run_seed")
    b.add_argument("--temperature", type=float, default=1.0)
    b.add_argument("--determinism", type=parse_cell, help="run this cell twice and compare")
    b.add_argument("--out", required=True)
    b.add_argument("--no-reset", action="store_true", help="do not empty the simulation database first")
    args = ap.parse_args()
    if args.cmd == "batch":
        batch(args)


if __name__ == "__main__":
    main()
