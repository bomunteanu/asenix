"""How trustworthy is a practice score? Build one throwaway world with the full
clairvoyant search and look at how much practice and held-out scores disagree
for the textbook rule at each of its 25 settings.

  python3 stage0/sched/check_noise.py OUT.json [seed] [ref_seconds]
"""
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import problem as P  # noqa: E402
from problem import sim  # noqa: E402

if __name__ == "__main__":
    path, seed = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 999
    secs = float(sys.argv[3]) if len(sys.argv) > 3 else 40.0
    t0 = time.time()
    if os.path.exists(path):
        world = json.load(open(path))
    else:
        world = P.make_world(seed, secs)
        json.dump(world, open(path, "w"))
    cases = world["cases"]
    pr = [c for c in cases if c["set"] == "practice"]
    he = [c for c in cases if c["set"] == "held"]
    r = world["regime"]
    print(f"world {seed} ({time.time() - t0:.0f} s): {r['families']} families, busy {r['utilisation']:.2f}, runs {r['run_persistence']:.1f}, rush {r['rush_amplitude']:.1f}, "
          f"slack {r['slack'][0]:.1f}-{r['slack'][1]:.1f}, weights {r['weight_rule']}")
    print(f"  textbook total cost is {sum(c['base'] for c in cases) / sum(c['ref'] for c in cases):.2f} x the clairvoyant's; first-come {sum(c['fifo'] for c in cases) / sum(c['ref'] for c in cases):.1f} x")
    rows = []
    for g in P.ATCS_GRID:
        cp = [sim.run_episode(c["episode"], P.atcs(*g))[0] for c in pr]
        ch = [sim.run_episode(c["episode"], P.atcs(*g))[0] for c in he]
        rows.append((g, P.set_score(cp, pr), P.set_score(ch, he)))
    rows.sort(key=lambda x: -x[1])
    for g, a, b in rows[:6]:
        print(f"  settings {g}: practice {a:6.1f}  true {b:6.1f}")
    ok = [(a, b) for _, a, b in rows if a > -100 and b > -100]
    print(f"  over the {len(ok)} settings above the floor: practice minus true, mean {statistics.fmean(a - b for a, b in ok):+.1f}, spread (sd) {statistics.stdev(a - b for a, b in ok):.1f}")
    print(f"  best setting by practice: practice {rows[0][1]:.1f}, true {rows[0][2]:.1f}; best possible true {max(b for _, _, b in rows):.1f}")
