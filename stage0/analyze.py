"""Analyse stage-0 colony runs.

Per run: best score; normalised regret at budget = (optimum - best) /
(optimum - median random config); area under the normalised best-so-far
curve (mean over evaluations of (best_so_far - median) / (optimum - median));
duplicate rate; share of evaluations in dead zones, in the global basin and
in the trap basin; first round with an evaluation in the global basin; and,
for pheromone runs, engagement flags:
  radius measured by round 2;
  median neighbour count (median over rounds >= 2 of each round's median)
    between 2 and 12;
  at least 20% of atoms with non-zero attraction in every round from 5 on;
  median (over rounds) top/bottom draw-probability ratio at least 5.

Across runs: pheromone - random and pheromone - leaderboard, paired by
(family, policy, temperature, world, run seed), with a bootstrap 95% interval
that resamples worlds. Pheromone runs that fail engagement are invalid: they
are listed separately and their pairs are dropped, never averaged in.

Usage: python3 stage0/analyze.py results/stage0/<batch> [more dirs] [--out analysis.json]
"""

import argparse
import glob
import json
import os
import random
import statistics


def load_run(path):
    start, evals, rounds, end = None, [], [], None
    with open(path) as f:
        for line in f:
            rec = json.loads(line)
            k = rec["kind"]
            if k == "run_start":
                start = rec
            elif k == "evaluation":
                evals.append(rec)
            elif k == "round":
                rounds.append(rec)
            elif k == "run_end":
                end = rec
    return start, evals, rounds, end


def engagement(rounds):
    by_round = {r["round"]: r for r in rounds}
    measured_by_2 = any(by_round.get(i, {}).get("radius_source") == "measured" for i in (1, 2))
    medians = [r["neighbour_counts"]["median"] for r in rounds if r["round"] >= 2 and r.get("neighbour_counts")]
    median_nc = statistics.median(medians) if medians else None
    late = [r["share_attraction_nonzero"] for r in rounds if r["round"] >= 5]
    ratios = [r["draw_probability"]["top_bottom_ratio"] for r in rounds
              if r.get("draw_probability") and r["draw_probability"]["top_bottom_ratio"]]
    median_ratio = statistics.median(ratios) if ratios else None
    flags = {
        "radius_measured_by_round_2": measured_by_2,
        "median_neighbour_count_2_to_12": median_nc is not None and 2 <= median_nc <= 12,
        "attraction_nonzero_20pct_from_round_5": bool(late) and min(late) >= 0.2,
        "median_top_bottom_ratio_at_least_5": median_ratio is not None and median_ratio >= 5,
    }
    return flags, {
        "median_neighbour_count": median_nc,
        "min_share_attraction_nonzero_from_round_5": min(late) if late else None,
        "median_top_bottom_ratio": median_ratio,
    }


def run_metrics(path):
    start, evals, rounds, end = load_run(path)
    w = start["world"]
    opt, med = w["optimum"], w["median_random"]
    gap = opt - med
    best, curve = float("-inf"), []
    first_global = None
    for e in evals:
        best = max(best, e["score"])
        curve.append((best - med) / gap)
        if first_global is None and e["basin"] == "global":
            first_global = e["round"]
    n = len(evals)
    out = {
        "file": os.path.basename(path),
        "family": start["family"], "world_seed": start["world_seed"], "arm": start["arm"],
        "policy": start["policy"], "run_seed": start["run_seed"], "temperature": start["temperature"],
        "evaluations": n, "seconds": end["seconds"] if end else None,
        "optimum": opt, "median_random": med, "best": best,
        "regret": (opt - best) / gap,
        "auc": statistics.fmean(curve) if curve else None,
        "duplicate_rate": sum(e["duplicate"] for e in evals) / n,
        "dead_share": sum(e["dead_zone"] for e in evals) / n,
        "global_share": sum(e["basin"] == "global" for e in evals) / n,
        "trap_share": sum(e["basin"] == "trap" for e in evals) / n,
        "first_global_round": first_global,
    }
    if start["arm"] == "pheromone":
        flags, values = engagement(rounds)
        out["engagement"] = flags
        out["engagement_values"] = values
        out["engaged"] = all(flags.values())
    else:
        out["engaged"] = True
    return out


def bootstrap_ci(pairs, n_boot=10_000, seed=0):
    """pairs: list of (world, diff). Resample worlds with replacement."""
    by_world = {}
    for wld, d in pairs:
        by_world.setdefault(wld, []).append(d)
    worlds = sorted(by_world)
    rng = random.Random(seed)
    means = []
    for _ in range(n_boot):
        sample = [d for wld in (rng.choice(worlds) for _ in worlds) for d in by_world[wld]]
        means.append(statistics.fmean(sample))
    means.sort()
    return means[int(0.025 * n_boot)], means[int(0.975 * n_boot) - 1]


def compare(runs, metric):
    key = lambda r: (r["family"], r["policy"], r["temperature"], r["world_seed"], r["run_seed"])  # noqa: E731
    by = {}
    for r in runs:
        by.setdefault(key(r), {})[r["arm"]] = r
    out = {}
    for other in ("random", "leaderboard"):
        groups = {}
        for k, arms in by.items():
            if "pheromone" in arms and other in arms and arms["pheromone"]["engaged"]:
                groups.setdefault(k[:3], []).append((k[3], arms["pheromone"][metric] - arms[other][metric]))
        for g, pairs in groups.items():
            label = f"{g[0]}/{g[1]}/T={g[2]}: pheromone - {other}"
            entry = {"pairs": len(pairs), "worlds": len({w for w, _ in pairs}),
                     "mean_difference": statistics.fmean(d for _, d in pairs)}
            if len({w for w, _ in pairs}) >= 2:
                entry["bootstrap_95ci_over_worlds"] = bootstrap_ci(pairs)
            out[label] = entry
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--out")
    args = ap.parse_args()
    files = sorted(f for d in args.dirs for f in glob.glob(os.path.join(d, "*.jsonl")) if not f.endswith("-repeat.jsonl"))
    runs = [run_metrics(f) for f in files]
    valid = [r for r in runs if r["engaged"]]
    invalid = [r for r in runs if not r["engaged"]]
    report = {
        "runs": runs,
        "invalid_runs": [{"file": r["file"], "engagement": r.get("engagement"), "values": r.get("engagement_values")}
                         for r in invalid],
        "comparisons": {m: compare(valid, m) for m in ("regret", "auc", "global_share")},
    }
    cols = ["file", "arm", "best", "regret", "auc", "duplicate_rate", "dead_share", "global_share",
            "trap_share", "first_global_round", "engaged"]
    print("\t".join(cols))
    for r in runs:
        print("\t".join(f"{r[c]:.4f}" if isinstance(r[c], float) else str(r[c]) for c in cols))
    for r in runs:
        if r["arm"] == "pheromone":
            print(r["file"], "engagement:", json.dumps(r["engagement"]), json.dumps(r["engagement_values"]))
    print(json.dumps(report["comparisons"], indent=1))
    if args.out:
        with open(args.out, "w") as f:
            json.dump(report, f, indent=1)


if __name__ == "__main__":
    main()
