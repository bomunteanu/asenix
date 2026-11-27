"""How much room is there between textbook policies and the clairvoyant?

For a few worlds: where first-come-first-served, weighted shortest job, and
the textbook index rule tuned to each world land on the scale where 0 is the
textbook rule with its usual settings and 100 is a long search that knows the
future.

  python3 stage0/sched/headroom.py [seconds per clairvoyant search]
"""
import multiprocessing
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import problem as P  # noqa: E402
from problem import sim  # noqa: E402

if __name__ == "__main__":
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0
    t = time.time()
    for ws in (11, 22, 33, 44, 55, 66):
        regime = P.make_regime(ws)
        eps = [P.make_episode(regime, f"{ws}:{k}") for k in range(8)]
        with multiprocessing.Pool(8) as pool:
            refs = [r[0] for r in pool.map(P.clairvoyant, [(e, seconds, k) for k, e in enumerate(eps)])]
        base = [sim.run_episode(e, P.atcs(*P.TEXTBOOK))[0] for e in eps]

        def score(policy):
            return statistics.fmean(P.normalised(sim.run_episode(e, policy)[0], b, r) for e, b, r in zip(eps, base, refs))
        grid = {(a, b): score(P.atcs(a, b)) for a, b in P.ATCS_GRID}
        best = max(grid, key=grid.get)
        setup_scale = statistics.fmean(x for row in regime["setup"] for x in row if x) / statistics.fmean(regime["dur_mean"])
        print(f"world {ws}: {regime['families']} families, switch cost {setup_scale:.1f} jobs, busy {regime['utilisation']:.2f}, "
              f"runs {regime['run_persistence']:.1f}, rush {regime['rush_amplitude']:.1f}, slack {regime['slack'][0]:.1f}-{regime['slack'][1]:.1f}, weights {regime['weight_rule']}")
        print(f"   cost: textbook rule {statistics.fmean(base):8.1f}   clairvoyant {statistics.fmean(refs):8.1f}")
        print(f"   score: first-come {score(sim.fifo):6.1f} | weighted-shortest {score(P.wspt):6.1f} | textbook rule 0 by definition ({grid[P.TEXTBOOK]:.1f}) "
              f"| textbook rule tuned to this world {grid[best]:5.1f} at {best} | clairvoyant 100", flush=True)
    print("elapsed", round(time.time() - t), "s")
