"""Calibrate the world generator against baselines that never touch the hub,
then freeze its parameters.

Baselines, each at a colony's budget of 400 evaluations (16 x 25):
  random      400 uniform configurations;
  climbers    16 independent hill-climbers, 25 steps each (accept if better);
  greedy      a greedy parallel climb: round 1 is 16 random configurations,
              then every round all 16 mutate the best configuration so far;
and a 20,000-evaluation long search (restarted first-improvement local
search over single-knob moves), which also checks the exact optimum is
never exceeded.

Targets (over CALIBRATION_SEEDS worlds per family; "within x%" means
best >= (1 - x) * optimum):
  deceptive  random leaves >= 60% of the gap between the median random
             configuration and the optimum (median over worlds);
             greedy fails to get within 10% in 40-80% of runs (the share of
             worlds where it fails in most repetitions is also reported);
             most failed greedy climbs end in the trap basin (structural check);
             the long search gets within 5% in >= 90% of worlds.
  smooth     greedy gets within 10% in >= 80% of runs.

Usage:
  python3 stage0/calibrate_world.py --params candidate.json   # evaluate candidate parameters
  python3 stage0/calibrate_world.py --freeze                  # evaluate world.FROZEN_PARAMS and write
                                                              # results/stage0/world_frozen.json
"""

import argparse
import collections
import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import world as W  # noqa: E402

CALIBRATION_SEEDS = list(range(10_000, 10_020))
GREEDY_REPS = 5
BUDGET_ROUNDS = 25
ANTS = 16
LONG_BUDGET = 20_000
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FROZEN_FILE = os.path.join(ROOT, "results", "stage0", "world_frozen.json")


def random_search(w, rng, n=ANTS * BUDGET_ROUNDS):
    return max(w.score(w.random_config(rng)) for _ in range(n))


def independent_climbers(w, rng):
    best = -1.0
    for _ in range(ANTS):
        cur = w.random_config(rng)
        cur_s = w.score(cur)
        best = max(best, cur_s)
        for _ in range(BUDGET_ROUNDS - 1):
            child = W.mutate(cur, rng)
            s = w.score(child)
            best = max(best, s)
            if s > cur_s:
                cur, cur_s = child, s
    return best


def greedy_parallel(w, rng):
    """Returns (best score, best configuration)."""
    pop = [w.random_config(rng) for _ in range(ANTS)]
    scored = [(w.score(c), c) for c in pop]
    best_s, best = max(scored)
    for _ in range(BUDGET_ROUNDS - 1):
        children = [W.mutate(best, rng) for _ in range(ANTS)]
        for c in children:
            s = w.score(c)
            if s > best_s:
                best_s, best = s, c
    return best_s, best


def long_search(w, rng, budget=LONG_BUDGET):
    """Restarted first-improvement local search over all single-knob moves."""
    evals = 0
    best = -1.0
    moves = [(k, l) for k in range(W.N_KNOBS) for l in range(W.N_LEVELS)]
    while evals < budget:
        cur = w.random_config(rng)
        cur_s = w.score(cur)
        evals += 1
        best = max(best, cur_s)
        improved = True
        while improved and evals < budget:
            improved = False
            rng.shuffle(moves)
            for k, l in moves:
                if cur[k] == l:
                    continue
                cand = cur[:k] + (l,) + cur[k + 1:]
                s = w.score(cand)
                evals += 1
                if s > cur_s:
                    cur, cur_s = cand, s
                    best = max(best, s)
                    improved = True
                    break
                if evals >= budget:
                    break
    assert best <= w.optimum + 1e-9, f"search {best} exceeded the computed optimum {w.optimum}"
    return best


def evaluate(params, verbose=True):
    rows = []
    for family in ("deceptive", "smooth"):
        for seed in CALIBRATION_SEEDS:
            w = W.World(family, seed, params)
            rng = random.Random(f"calib:{family}:{seed}")
            opt, med = w.optimum, w.median_random
            gap = opt - med
            r = random_search(w, rng)
            c = independent_climbers(w, rng)
            greedy_runs = [greedy_parallel(w, rng) for _ in range(GREEDY_REPS)]
            greedy = [g for g, _ in greedy_runs]
            lng = long_search(w, rng)
            rows.append({
                "family": family, "seed": seed, "optimum": round(opt, 4),
                "median_random": round(med, 4), "optimum_basin": w.basin(w.optimum_config),
                "random_gap_left": round((opt - r) / gap, 4),
                "climbers_gap_left": round((opt - c) / gap, 4),
                "greedy_within_10pct": [g >= 0.9 * opt for g in greedy],
                "greedy_gap_left": [round((opt - g) / gap, 4) for g in greedy],
                "greedy_failure_basins": [w.basin(c) for g, c in greedy_runs if g < 0.9 * opt],
                "long_within_5pct": lng >= 0.95 * opt,
                "long_gap_left": round((opt - lng) / gap, 4),
            })
    summary = summarise(rows)
    if verbose:
        print(json.dumps(summary, indent=1))
    return rows, summary


def summarise(rows):
    out = {}
    for family in ("deceptive", "smooth"):
        fr = [r for r in rows if r["family"] == family]
        greedy_runs = [ok for r in fr for ok in r["greedy_within_10pct"]]
        out[family] = {
            "worlds": len(fr),
            "optimum_median": round(statistics.median(r["optimum"] for r in fr), 2),
            "median_random_median": round(statistics.median(r["median_random"] for r in fr), 2),
            "random_gap_left_median": round(statistics.median(r["random_gap_left"] for r in fr), 3),
            "random_gap_left_min": round(min(r["random_gap_left"] for r in fr), 3),
            "climbers_gap_left_median": round(statistics.median(r["climbers_gap_left"] for r in fr), 3),
            "greedy_fail_rate": round(1 - sum(greedy_runs) / len(greedy_runs), 3),
            # Per world: does the greedy climb fail in a majority of its repetitions?
            "greedy_fail_world_majority": round(
                sum(sum(not ok for ok in r["greedy_within_10pct"]) * 2 > len(r["greedy_within_10pct"]) for r in fr)
                / len(fr), 3),
            "greedy_gap_left_median": round(statistics.median(g for r in fr for g in r["greedy_gap_left"]), 3),
            "long_within_5pct_rate": round(sum(r["long_within_5pct"] for r in fr) / len(fr), 3),
            "greedy_failures_by_basin": dict(collections.Counter(b for r in fr for b in r["greedy_failure_basins"])),
            "optimum_in_global_basin": sum(r["optimum_basin"] == "global" for r in fr),
        }
    d, s = out["deceptive"], out["smooth"]
    out["targets"] = {
        "deceptive_random_leaves_60pct": d["random_gap_left_median"] >= 0.6,
        "deceptive_greedy_fails_40_80pct": 0.4 <= d["greedy_fail_rate"] <= 0.8,
        "deceptive_long_search_within_5pct_90pct": d["long_within_5pct_rate"] >= 0.9,
        "smooth_greedy_within_10pct_80pct": (1 - s["greedy_fail_rate"]) >= 0.8,
        # Structural, not one of the four tuning targets: the trap has to be
        # what catches the greedy climb, not a near-miss of the global basin.
        "deceptive_greedy_failures_mostly_in_trap": (
            d["greedy_failures_by_basin"].get("trap", 0) * 2 > sum(d["greedy_failures_by_basin"].values())),
    }
    out["all_targets_met"] = all(out["targets"].values())
    return out


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--params", help="JSON file with candidate parameters")
    g.add_argument("--freeze", action="store_true", help="evaluate world.FROZEN_PARAMS and write the frozen file")
    args = ap.parse_args()

    if args.params:
        with open(args.params) as f:
            params = json.load(f)
        evaluate(params)
        return

    if W.FROZEN_PARAMS is None:
        sys.exit("world.FROZEN_PARAMS is not set")
    if os.path.exists(FROZEN_FILE):
        with open(FROZEN_FILE) as f:
            existing = json.load(f)
        if existing.get("params_hash") != W.params_hash(W.FROZEN_PARAMS):
            sys.exit("a different parameter set is already frozen; parameters may not change after freezing")
    t0 = time.time()
    rows, summary = evaluate(W.FROZEN_PARAMS)
    if not summary["all_targets_met"]:
        sys.exit("calibration targets not met; not freezing")
    os.makedirs(os.path.dirname(FROZEN_FILE), exist_ok=True)
    with open(FROZEN_FILE, "w") as f:
        json.dump({
            "params": W.FROZEN_PARAMS,
            "params_hash": W.params_hash(W.FROZEN_PARAMS),
            "calibration_seeds": CALIBRATION_SEEDS,
            "greedy_reps_per_world": GREEDY_REPS,
            "summary": summary,
            "rows": rows,
            "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "seconds": round(time.time() - t0, 1),
        }, f, indent=1)
    print("frozen ->", FROZEN_FILE)


if __name__ == "__main__":
    main()
