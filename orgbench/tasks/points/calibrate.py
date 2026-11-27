"""Calibration of the points task, without agents: a fixed, deliberately plain reference optimiser,
run as a submitted program through Points().evaluate, so inside the sandbox under the task's CPU
limit, once per (n, seed). Not given to agents.

    python3 -m orgbench.tasks.points.calibrate --n 40 45 50 55 60 --seeds 10

The optimiser was fixed in advance and is not tuned toward any outcome. From uniformly random
points it minimises the repulsion energy, the sum over pairs of (m0/d)^k with m0 = 1/sqrt(n), by
gradient descent with a decreasing step and clamping to the square, for k = 8, 16, 32, 64 in
turn; it keeps the arrangement with the largest smallest distance, and restarts from new random
points until 90% of the CPU limit is used. Its random generator is seeded from the seed.
"""
import argparse
import json
import os
import statistics
import tempfile

from .task import Points

OPTIMISER = '''"""The reference optimiser of the points calibration (orgbench/tasks/points/calibrate.py)."""
import json
import math
import random
import time

N, SEED, LIMIT = {n}, {seed}, {limit}
STEPS = 300                      # descent steps for each exponent
EXPONENTS = (8, 16, 32, 64)


def smallest(p):
    return min(math.hypot(p[i][0] - p[j][0], p[i][1] - p[j][1]) for i in range(N) for j in range(i + 1, N))


def descend(p, k, stop):
    """Gradient descent on the sum over pairs of (m0/d)^k, m0 = 1/sqrt(N); None if the time runs out.
    The step shrinks from m0/2 to m0/1000; the point that moves most moves by the step. Weights are
    taken relative to the current smallest distance, which changes their scale, not the direction."""
    m0 = 1 / math.sqrt(N)
    for t in range(STEPS):
        if time.process_time() > stop:
            return None
        step = m0 / 2 * (1 / 500) ** (t / (STEPS - 1))
        pairs = [(i, j, p[i][0] - p[j][0], p[i][1] - p[j][1]) for i in range(N) for j in range(i + 1, N)]
        near = max(min(dx * dx + dy * dy for _, _, dx, dy in pairs), 1e-300)     # two points can meet in a corner
        g = [[0.0, 0.0] for _ in range(N)]
        for i, j, dx, dy in pairs:
            w = (near / max(dx * dx + dy * dy, 1e-300)) ** (k / 2 + 1)
            g[i][0] += w * dx
            g[i][1] += w * dy
            g[j][0] -= w * dx
            g[j][1] -= w * dy
        scale = step / (max(math.hypot(gx, gy) for gx, gy in g) or 1.0)
        p = [[min(1.0, max(0.0, x + gx * scale)), min(1.0, max(0.0, y + gy * scale))] for (x, y), (gx, gy) in zip(p, g)]
    return p


def construct():
    rng = random.Random(SEED)
    stop = 0.9 * LIMIT
    best, best_m, singles = None, -1.0, []
    while time.process_time() < stop:
        p, this = [[rng.random(), rng.random()] for _ in range(N)], -1.0
        for k in EXPONENTS:
            p = descend(p, k, stop)
            if p is None:
                break
            m = smallest(p)
            this = max(this, m)
            if m > best_m:
                best, best_m = p, m
        else:
            singles.append(round(this, 6))
    print(json.dumps({{"restarts": len(singles), "singles": singles}}))
    return best
'''


def run(n, seeds, task=None):
    """[(smallest distance found, the optimiser's own report)] for seeds 1 to `seeds`."""
    task = task or Points()
    world = task.build_world(n)
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for seed in range(1, seeds + 1):
            folder = os.path.join(tmp, str(seed))
            os.makedirs(folder)
            with open(os.path.join(folder, "construct.py"), "w") as f:
                f.write(OPTIMISER.format(n=n, seed=seed, limit=task.limits.cpu_seconds))
            ev = task.evaluate(world, folder, "practice")
            report = next((json.loads(line) for line in ev.feedback.splitlines() if line.startswith('{"restarts"')),
                          {"restarts": 0, "singles": []})
            out.append((ev.log["m"], report))
    return world, out


def table(n, world, rows):
    best = world["best"]
    pct = [100 * m / best if m is not None else float("nan") for m, _ in rows]
    singles = sorted(100 * s / best for _, r in rows for s in r["singles"])
    lines = [f"n = {n}: best known smallest distance {best:.12f}, starting grid {world['start']:.6f}",
             "  per seed, % of best: " + " ".join(f"{p:.2f}" for p in pct),
             f"  restarts per run (median): {statistics.median(r['restarts'] for _, r in rows):g}",
             "  single restarts, % of best: " + (f"min {singles[0]:.2f}, median {statistics.median(singles):.2f}, "
                                                f"max {singles[-1]:.2f} ({len(singles)} restarts)" if singles else "none completed"),
             f"  seeds reaching 99.5%: {sum(p >= 99.5 for p in pct)} of {len(rows)}"]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m orgbench.tasks.points.calibrate")
    ap.add_argument("--n", type=int, nargs="+", required=True, help="numbers of points")
    ap.add_argument("--seeds", type=int, default=10, help="runs per n, seeds 1 to N (default 10)")
    args = ap.parse_args(argv)
    task = Points()
    print(f"points: the reference optimiser, {task.limits.cpu_seconds:g} CPU seconds per run, in the sandbox")
    for n in args.n:
        world, rows = run(n, args.seeds, task)
        print(table(n, world, rows), flush=True)


if __name__ == "__main__":
    main()
