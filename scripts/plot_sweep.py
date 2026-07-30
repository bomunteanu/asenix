#!/usr/bin/env python3
"""Plot the ablation: best metric against cumulative spend, one line per arm.

    python scripts/plot_sweep.py results/sweep-mnist-20260730_120000/

Reads `episodes.jsonl` and `manifest.json` written by `asenix sweep` and writes
`summary.csv`, plus `best_vs_spend.png` / `.svg` when matplotlib is available.

Dependencies
------------
The analysis is pure standard library, so the numbers can always be produced —
on a CI runner, in a container, over ssh on a box nobody wants to pip-install
on. matplotlib is used only to draw the figure and is optional; without it the
script still writes the CSV and prints the comparison table.

Why this chart
--------------
The question is not "does the colony find good results" — a single agent with
enough budget will too. It is "does pheromone-mediated coordination find them
for less". That makes spend the x-axis: it is the resource being allocated and
the only axis on which three arms running different numbers of episodes are
comparable. Wall-clock would reward whichever arm got the quieter machine;
episode count would hide an arm whose episodes each cost triple.

Reading it
----------
Each arm is a running maximum over spend, averaged across seeds, with a band
showing seed-to-seed spread. The claim under test is that the `pheromone` line
sits above the others at equal x. Three ways it can fail, all worth seeing:

  * the lines overlap within the bands — coordination does nothing measurable;
  * `random` matches `pheromone` — sharing atoms is the whole benefit and the
    stigmergic ranking adds nothing;
  * `pheromone` wins only past the budget every arm reached — an artefact of
    unequal budgets, not an effect. The x-axis marks the common spend for
    exactly this reason, and the summary compares arms only there.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

# Colour-blind-safe (Wong), ordered so the treatment arm reads as the emphasis.
ARM_STYLE = {
    "pheromone": {"color": "#0173B2", "marker": "o", "zorder": 3},
    "random": {"color": "#DE8F05", "marker": "s", "zorder": 2},
    "independent": {"color": "#949494", "marker": "^", "zorder": 1},
    "surrogate": {"color": "#029E73", "marker": "D", "zorder": 4},
}
ARM_ORDER = ("surrogate", "pheromone", "random", "independent")
GRID_POINTS = 200


def load(run_dir: Path):
    episodes_path = run_dir / "episodes.jsonl"
    if not episodes_path.exists():
        sys.exit(f"no episodes.jsonl in {run_dir}")

    rows = []
    for i, line in enumerate(episodes_path.read_text().splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            print(f"  warning: skipping malformed line {i}: {e}", file=sys.stderr)

    if not rows:
        sys.exit(f"{episodes_path} contained no usable rows")

    manifest = {}
    manifest_path = run_dir / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())

    return rows, manifest


def running_max_curve(rows):
    """One seed's (spend, best-so-far) trace, sorted and made monotonic.

    `best_metric` from the hub is already a corpus-wide maximum, but an atom can
    be retracted between samples, so monotonicity is enforced here rather than
    assumed. A curve that dipped would misread as the arm getting worse.
    """
    rows = sorted(rows, key=lambda r: r["cumulative_cost_usd"])
    xs, ys = [], []
    best = None
    for r in rows:
        m = r.get("best_metric")
        if m is None:
            continue
        best = m if best is None else max(best, m)
        xs.append(r["cumulative_cost_usd"])
        ys.append(best)
    return xs, ys


def step_at(xs, ys, spend):
    """Value of a step curve at `spend`, or None before its first sample.

    Step, not linear interpolation: the metric is only known to have improved
    *at* the episode that produced it. Drawing a diagonal between two samples
    would invent progress at spend levels where none was observed, which is
    precisely the flattery this chart exists to avoid.
    """
    value = None
    for x, y in zip(xs, ys):
        if x <= spend:
            value = y
        else:
            break
    return value


def mean(values):
    return sum(values) / len(values) if values else None


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)

    run_dir = Path(sys.argv[1])
    rows, manifest = load(run_dir)
    metric = manifest.get("metric", rows[0].get("metric_key", "metric"))

    # A run against a degraded hub is not a measurement. Say so on the chart
    # itself — a caption is the only place the warning stays attached once the
    # figure has been pasted into a document.
    degraded_rows = sum(1 for r in rows if r.get("degraded_atoms", 0) > 0)
    invalid = bool(manifest.get("hub_semantic_degraded")) or degraded_rows > 0

    by_arm_seed = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by_arm_seed[r["arm"]][r["seed"]].append(r)

    # Clip comparisons to the largest spend every arm actually reached.
    # Comparing past that point compares an arm that kept going against one
    # that stopped.
    per_arm_min_seed_max = {
        arm: min(max(r["cumulative_cost_usd"] for r in rs) for rs in seeds.values())
        for arm, seeds in by_arm_seed.items()
    }
    common_max = min(per_arm_min_seed_max.values()) if per_arm_min_seed_max else 0.0
    overall_max = max(r["cumulative_cost_usd"] for r in rows)

    grid = [overall_max * i / (GRID_POINTS - 1) for i in range(GRID_POINTS)]

    series = {}
    summary_rows = []

    for arm in ARM_ORDER:
        if arm not in by_arm_seed:
            continue
        seeds = by_arm_seed[arm]

        curves = [running_max_curve(rs) for _, rs in sorted(seeds.items())]

        means, los, his = [], [], []
        for g in grid:
            vals = [v for v in (step_at(xs, ys, g) for xs, ys in curves) if v is not None]
            means.append(mean(vals))
            los.append(min(vals) if vals else None)
            his.append(max(vals) if vals else None)

        series[arm] = (means, los, his, len(curves))

        at_common = mean(
            [v for v in (step_at(xs, ys, common_max) for xs, ys in curves) if v is not None]
        )
        summary_rows.append(
            {
                "arm": arm,
                "seeds": len(curves),
                "episodes": sum(len(rs) for rs in seeds.values()),
                "spend_usd": round(
                    sum(max(r["cumulative_cost_usd"] for r in rs) for rs in seeds.values()), 4
                ),
                "common_spend_usd": round(common_max, 4),
                f"mean_best_{metric}_at_common_spend": (
                    round(at_common, 6) if at_common is not None else None
                ),
            }
        )

    csv_path = run_dir / "summary.csv"
    if summary_rows:
        with csv_path.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
            writer.writeheader()
            writer.writerows(summary_rows)
        print(f"  wrote {csv_path}")

    print()
    print(f"  Best {metric} at the common spend of ${common_max:.2f}:")
    for row in summary_rows:
        value = row[f"mean_best_{metric}_at_common_spend"]
        print(
            f"    {row['arm']:<12} {row['episodes']:>4} episodes  "
            f"${row['spend_usd']:>8.2f} total  →  "
            f"{value if value is not None else '—'}"
        )

    _render(run_dir, grid, series, metric, manifest, common_max, overall_max, invalid)

    if invalid:
        print()
        print("  WARNING: this run had degraded embeddings and measures nothing.")
        sys.exit(2)


def _render(run_dir, grid, series, metric, manifest, common_max, overall_max, invalid):
    """Draw the figure if matplotlib is installed; otherwise say so and move on."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print()
        print("  matplotlib not installed — wrote summary.csv only.")
        print("  For the figure: pip install matplotlib")
        return

    fig, ax = plt.subplots(figsize=(8.5, 5.2))

    for arm, (means, los, his, n_seeds) in series.items():
        style = ARM_STYLE[arm]
        # Drop the leading region where no seed has reported yet, so the line
        # starts where data starts rather than at an implied zero.
        pts = [(g, m, lo, hi) for g, m, lo, hi in zip(grid, means, los, his) if m is not None]
        if not pts:
            continue
        gx = [p[0] for p in pts]
        ax.plot(
            gx,
            [p[1] for p in pts],
            label=f"{arm} (n={n_seeds} seeds)",
            linewidth=2.2,
            color=style["color"],
            zorder=style["zorder"],
        )
        ax.fill_between(
            gx,
            [p[2] for p in pts],
            [p[3] for p in pts],
            color=style["color"],
            alpha=0.15,
            linewidth=0,
            zorder=style["zorder"],
        )

    if common_max < overall_max:
        ax.axvspan(common_max, overall_max, color="#000000", alpha=0.05, zorder=0)
        ax.axvline(common_max, color="#666666", linestyle=":", linewidth=1.2)
        ax.text(
            common_max,
            ax.get_ylim()[0],
            "  arms diverge in budget →",
            fontsize=8,
            color="#666666",
            va="bottom",
        )

    ax.set_xlabel("Cumulative spend (USD)")
    ax.set_ylabel(f"Best {metric} found")
    title = "Coordination ablation: best result per dollar"
    if invalid:
        title += "  —  INVALID RUN"
    ax.set_title(title, fontsize=13, fontweight="bold")
    ax.legend(frameon=False, loc="lower right")
    ax.grid(alpha=0.25, linewidth=0.6)
    ax.spines[["top", "right"]].set_visible(False)

    caption = (
        f"template={manifest.get('template_slug', '?')}  "
        f"agents/episode={manifest.get('agents_per_episode', '?')}  "
        f"budget/cell=${manifest.get('budget_usd_per_cell', '?')}"
    )
    if invalid:
        caption = (
            "DEGRADED EMBEDDINGS — the pheromone arm's ranking was noise, so this "
            "chart does not measure coordination.\n" + caption
        )
    fig.text(0.01, 0.005, caption, fontsize=7.5, color="#B00020" if invalid else "#666666")
    fig.tight_layout(rect=(0, 0.05 if invalid else 0.025, 1, 1))

    for ext in ("png", "svg"):
        out = run_dir / f"best_vs_spend.{ext}"
        fig.savefig(out, dpi=160)
        print(f"  wrote {out}")


if __name__ == "__main__":
    main()
