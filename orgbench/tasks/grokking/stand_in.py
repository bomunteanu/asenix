"""A scripted stand-in for a real agent on the grokking task, for runs that spend nothing.

  python3 stand_in.py          (run inside a prepared agent folder)

It uses the lab only through `python3 lab.py`, as an agent would. It fetches the best program on its board, if
there is one (which also brings that program's data), runs all its experiments in one file of random settings
(when it holds a part of the map, it does not know which: while lines are refused and experiments are left, it
runs further files of fresh random settings, one line for each experiment left, 400 files at most; a line beyond
the experiments left is not tried, so longer files would gain nothing),
saves data.json, and submits a predictor that fits itself to data.json when loaded: the share of the K nearest
runs that grokked, and the average log2 steps of the K nearest runs that grokked, by a distance in which every
setting weighs the same. Then it hands over the better of the two.
"""
import ast
import os
import random
import re
import subprocess
import sys

import space                  # this folder's space.py (a script's own folder comes first on the path)

PROGRAM = '''import json
import math

SPANS = {spans!r}
START = {start!r}
K = 5
try:
    with open("data.json") as f:
        DATA = json.load(f)
except (OSError, ValueError):
    DATA = []


def distance(a, b):
    d = 0.0
    for name, (how, low, high) in SPANS.items():
        if how == "choice":
            d += a[name] != b[name]
        elif how == "even":
            d += abs(a[name] - b[name]) / (high - low)
        else:
            d += abs(math.log(a[name] / b[name])) / math.log(high / low)
    return d


def nearest(settings, runs):
    return sorted(runs, key=lambda m: distance(settings, m["settings"]))[:K]


def predict(settings):
    near = nearest(settings, DATA)
    timed = nearest(settings, [m for m in DATA if m["grokked"]])
    chance = sum(m["grokked"] for m in near) / len(near) if near else START[0]
    steps = 2 ** (sum(math.log2(m["steps"]) for m in timed) / len(timed)) if timed else START[1]
    return [chance, steps]
'''


def lab(*args):
    p = subprocess.run([sys.executable, "lab.py", *map(str, args)], capture_output=True, text=True)
    return p.stdout + p.stderr


if __name__ == "__main__":
    rng = random.Random(os.getcwd())
    best = None
    listed = [(int(m.group(1)), float(m.group(2))) for m in re.finditer(r"program (\d+)  practice score (-?[\d.]+)", lab("board"))]
    if listed:
        best = max(listed, key=lambda p: p[1])
        lab("fetch", best[0])
    left = int(re.search(r"experiments left: (\d+)", lab("status")).group(1))
    with open("design.txt", "w") as f:
        f.write("".join(space.line(space.draw(rng)) + "\n" for _ in range(left)))
    out = lab("experiment", "design.txt")
    for _ in range(399):                      # lines outside its part of the map, if it holds one, are refused: draw again
        if "not run, not counted" not in out:
            break
        left = int(re.search(r"experiments left: (\d+)", lab("status")).group(1))
        if not left:
            break
        with open("design.txt", "w") as f:
            f.write("".join(space.line(space.draw(rng)) + "\n" for _ in range(left)))
        out = lab("experiment", "design.txt")
    lab("data")
    with open("predictor.py") as f:
        start = next(ast.literal_eval(n.value) for n in ast.parse(f.read()).body
                     if isinstance(n, ast.Assign) and n.targets[0].id == "ANSWER")
    spans = {}
    for name in space.NAMES:
        if name in space.CHOICES:
            spans[name] = ("choice", None, None)
        else:
            low, high, how = space.RANGES[name]
            spans[name] = (how, low, high)
    with open("mine.py", "w") as f:
        f.write(PROGRAM.format(spans=spans, start=start))
    out = lab("submit", "mine.py", "the 5 nearest runs: their share that grokked, and when the nearest that grokked did")
    m = re.search(r"submission (\d+): practice score (-?[\d.]+)", out)
    if not m:
        sys.exit(out)
    if best is None or float(m.group(2)) > best[1]:
        best = (int(m.group(1)), float(m.group(2)))
    lab("handover", best[0], best[1] - 2, best[1] - 10, best[1] + 6, "scripted stand-in: nearest measurements")
    print('{"result": "scripted stand-in finished", "total_cost_usd": 0.0, "num_turns": 0}')
