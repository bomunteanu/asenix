#!/usr/bin/env python3
"""Per-seed detail behind `plot_sweep.py`'s arm means.

    python3 scripts/summarise_sweep.py results/sweep-simulated-v2

`plot_sweep.py` reports one number per arm at the common spend. With three
seeds that number can hide the thing worth knowing — whether the arms are
separated by more than seed-to-seed spread. This prints the per-seed finals,
the spread, and a Welch t against every other arm.

Three seeds is a very small sample. The t values below are here to stop a gap
being read as an effect when the seeds overlap, not to license the reverse.

Pure stdlib.
"""

import json
import math
import os
import sys
from collections import defaultdict
from pathlib import Path

ARM_ORDER = ("pheromone", "random", "surrogate", "independent")


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def var(xs):
    if len(xs) < 2:
        return float("nan")
    m = mean(xs)
    return sum((x - m) ** 2 for x in xs) / (len(xs) - 1)


def welch(a, b):
    """t and approximate df for two small unequal-variance samples."""
    va, vb = var(a), var(b)
    na, nb = len(a), len(b)
    se2 = va / na + vb / nb
    if not se2 or se2 != se2:
        return float("nan"), float("nan")
    t = (mean(a) - mean(b)) / math.sqrt(se2)
    df = se2 ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
    return t, df


def main():
    runs = [Path(p) for p in sys.argv[1:]] or [Path("results/sweep-simulated-v2")]
    rows = []
    for run in runs:
        for line in (run / "episodes.jsonl").open():
            if line.strip():
                r = json.loads(line)
                r["_run"] = run.name
                rows.append(r)

    # Running max per (run, arm, seed), and the common spend every cell reached.
    #
    # The run name is part of the cell key so several runs can be pooled: with
    # three seeds a gap has to be enormous before it clears the noise, and the
    # metric that discriminates here — episodes to reach a bar — has few enough
    # distinct values that three samples per arm say very little.
    cells = defaultdict(list)
    for r in rows:
        cells[(r["_run"], r["arm"], r["seed"])].append(r)
    common = min(max(e["cumulative_cost_usd"] for e in eps) for eps in cells.values())

    finals = defaultdict(list)
    for (run_name, arm, seed), eps in cells.items():
        eps.sort(key=lambda e: e["cumulative_cost_usd"])
        best = None
        for e in eps:
            if e["cumulative_cost_usd"] > common + 1e-9:
                break
            m = e.get("best_metric")
            if isinstance(m, (int, float)):
                best = m if best is None else max(best, m)
        finals[arm].append(((run_name, seed), best))

    print(f"\n  runs: {', '.join(r.name for r in runs)}")
    print(f"  common spend: ${common:.2f}   ({len(rows)} episodes, "
          f"{len(cells)} cells)\n")
    print(f"  {'arm':<13} {'per-seed best':<26} {'mean':>8} {'sd':>8}")
    print("  " + "-" * 58)
    samples = {}
    for arm in ARM_ORDER:
        if arm not in finals:
            continue
        vals = [v for _, v in sorted(finals[arm]) if v is not None]
        samples[arm] = vals
        per = "  ".join(f"{v:.4f}" for v in vals)
        sd = math.sqrt(var(vals)) if len(vals) > 1 else float("nan")
        sd_s = f"{sd:.4f}" if sd == sd else "—"
        print(f"  {arm:<13} {per:<26} {mean(vals):>8.4f} {sd_s:>8}")

    print(f"\n  pairwise (Welch t on {len(next(iter(samples.values())))} seeds/arm):")
    arms = [a for a in ARM_ORDER if a in samples]
    for i, a in enumerate(arms):
        for b in arms[i + 1:]:
            t, df = welch(samples[a], samples[b])
            gap = mean(samples[a]) - mean(samples[b])
            note = "" if abs(t) > 2.5 else "   (overlapping)"
            print(f"    {a:<13} - {b:<13} {gap:+.4f}   t = {t:+6.2f}  "
                  f"df≈{df:.1f}{note}")

    # Episodes to first reach a high bar. Once every coordinating arm saturates
    # the task's ceiling, the final value stops discriminating and this is the
    # only thing left that does — and it is the cost question the curve is
    # actually about.
    bar = float(os.environ.get("SWEEP_BAR", "0.95"))
    print(f"\n  episodes to first reach val_accuracy >= {bar}:")
    reached_by_arm = {}
    for arm in arms:
        reached = []
        for (run_name, a, seed), eps in sorted(cells.items()):
            if a != arm:
                continue
            eps.sort(key=lambda e: e["episode"])
            hit = next((e["episode"] for e in eps
                        if isinstance(e.get("best_metric"), (int, float))
                        and e["best_metric"] >= bar), None)
            reached.append(hit)
        shown = ", ".join("never" if h is None else str(h) for h in reached)
        hits = [h for h in reached if h is not None]
        reached_by_arm[arm] = hits
        avg = f"{mean(hits):.1f}" if hits else "—"
        print(f"    {arm:<13} {shown:<26} ({len(hits)}/{len(reached)} cells, mean {avg})")

    print("\n  pairwise on episodes-to-bar (cells that never reached it are")
    print("  excluded, which flatters the arm that failed to get there):")
    for i, a in enumerate(arms):
        for b in arms[i + 1:]:
            xa, xb = reached_by_arm[a], reached_by_arm[b]
            if len(xa) < 2 or len(xb) < 2:
                print(f"    {a:<13} - {b:<13} not comparable "
                      f"({len(xa)} vs {len(xb)} cells reached the bar)")
                continue
            t, df = welch(xa, xb)
            gap = mean(xa) - mean(xb)
            note = "" if abs(t) > 2.5 else "   (overlapping)"
            print(f"    {a:<13} - {b:<13} {gap:+.2f} episodes   t = {t:+6.2f}  "
                  f"df≈{df:.1f}{note}")
    print()


if __name__ == "__main__":
    main()
