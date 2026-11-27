"""Extra episodes for existing worlds: fresh draws from the same workshop, with the
baseline and clairvoyant costs the score needs. Used for the verifier's episode
set and, after a run, for a larger held-out set.

  python3 stage0/sched/build_extra.py SRC_WORLDS_DIR OUT_DIR NAME COUNT [ref seconds] [processes]

Writes OUT_DIR/world<w>_<NAME>.json for every SRC_WORLDS_DIR/world<w>.json.
Episode seeds are "<world seed>:<NAME>:<k>", so they never coincide with the
world's own practice and held-out episodes ("<world seed>:<k>").
"""
import glob
import json
import multiprocessing
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import problem as P  # noqa: E402
from problem import sim  # noqa: E402

ID_BASE = {"verify": 1000, "final": 2000}


def main(src, out, name, count, ref_seconds=40.0, processes=10):
    os.makedirs(out, exist_ok=True)
    worlds = []
    for path in sorted(glob.glob(os.path.join(src, "world[0-9]*.json"))):
        if not os.path.basename(path)[5:-5].isdigit():
            continue
        world = json.load(open(path))
        target = os.path.join(out, os.path.basename(path).replace(".json", f"_{name}.json"))
        if os.path.exists(target):
            print(f"{target} exists, skipped", flush=True)
            continue
        base_policy = P.atcs(*world["baseline"])
        cases = []
        for k in range(count):
            ep = P.make_episode(world["regime"], f"{world['seed']}:{name}:{k}")
            cases.append({"id": ID_BASE.get(name, 3000) + k, "set": name, "episode": ep,
                          "base": sim.run_episode(ep, base_policy)[0], "fifo": sim.run_episode(ep, sim.fifo)[0]})
        worlds.append((target, world, cases))
    jobs = [(c["episode"], ref_seconds, f"{world['seed']}:{name}:{c['id']}", world["baseline"])
            for _, world, cases in worlds for c in cases]
    t0 = time.time()
    with multiprocessing.Pool(processes) as pool:
        refs = pool.map(P.clairvoyant, jobs, chunksize=1)
    i = 0
    for target, world, cases in worlds:
        for c in cases:
            c["ref"] = refs[i][0]
            i += 1
        with open(target, "w") as f:
            json.dump({"seed": world["seed"], "set": name, "cases": cases}, f)
        print(f"{target}: {len(cases)} episodes, baseline cost over clairvoyant "
              f"{sum(c['base'] for c in cases) / sum(c['ref'] for c in cases):.2f}", flush=True)
    print(f"built in {round(time.time() - t0)} s", flush=True)


if __name__ == "__main__":
    a = sys.argv
    main(a[1], a[2], a[3], int(a[4]), float(a[5]) if len(a) > 5 else 40.0, int(a[6]) if len(a) > 6 else 10)
