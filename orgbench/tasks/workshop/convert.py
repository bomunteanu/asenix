"""Assemble the prototype's four workshop worlds into this format, without rebuilding them
(building one takes about 25 minutes). SRC is the prototype's results folder, results/sched:

  practice = the 24 practice episodes of SRC/compare1/worlds/world<w>.json
  held     = its 48 held-out episodes plus the 96 "final" episodes of SRC/rules1/worlds/world<w>_final.json
  verify   = the 192 episodes of SRC/rules1/worlds/world<w>_verify.json

Each converted world is checked: the three files belong to the same seed, the
sets have the expected sizes, and the starting policy derived from the world
is byte for byte the one the prototype's agents were given (world<w>_policy.py).
"""
import json
import os

KEEP = ("id", "episode", "base", "fifo", "ref")
SIZES = {"practice": 24, "held": 144, "verify": 192}


def convert(src, starting_files):
    """[(name, world)] for the prototype's worlds 0 to 3."""
    out = []
    for w in range(4):
        base = os.path.join(src, "compare1", "worlds", f"world{w}")
        main, final, verify = (_load(p) for p in (base + ".json", os.path.join(src, "rules1", "worlds", f"world{w}_final.json"),
                                                  os.path.join(src, "rules1", "worlds", f"world{w}_verify.json")))
        if not main["seed"] == final["seed"] == verify["seed"]:
            raise ValueError(f"world {w}: the files belong to different seeds")
        sets = {"practice": [c for c in main["cases"] if c["set"] == "practice"],
                "held": [c for c in main["cases"] if c["set"] == "held"] + final["cases"],
                "verify": verify["cases"]}
        world = {"task": "workshop", "seed": main["seed"], "regime": main["regime"], "baseline": main["baseline"],
                 "sets": {k: [{f: c[f] for f in KEEP} for c in v] for k, v in sets.items()}}
        sizes = {k: len(v) for k, v in world["sets"].items()}
        if sizes != SIZES:
            raise ValueError(f"world {w}: set sizes {sizes}, expected {SIZES}")
        with open(base + "_policy.py") as f:
            if starting_files(world)["policy.py"] != f.read():
                raise ValueError(f"world {w}: the derived starting policy differs from {base}_policy.py")
        out.append((f"world{w}", world))
    return out


def _load(path):
    with open(path) as f:
        return json.load(f)
