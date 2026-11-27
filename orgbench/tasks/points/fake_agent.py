"""A scripted stand-in for a real agent on the points task, for runs that spend no tokens.

It submits the starting program, fetches the best program on its board, nudges that
program's arrangement (or the one its own submission returned, when the fetched program
holds no numbers) by random moves that never shrink the smallest distance, submits a
program that returns the result, and hands over the better of its two submissions.
It reads numbers out of program text and never runs an agent's program.
Run inside a prepared agent folder.
"""
import ast
import json
import math
import os
import random
import re
import subprocess
import sys

from geometry import smallest


def lab(*args):
    p = subprocess.run([sys.executable, "lab.py", *map(str, args)], capture_output=True, text=True)
    return p.stdout + p.stderr


def submit(path, note):
    """(submission id, score, the arrangement it returned)."""
    out = lab("submit", path, note)
    m = re.search(r"submission (\d+): practice score (-?[\d.]+)", out)
    if not m:
        sys.exit(out)
    points = json.loads(re.search(r"arrangement returned: (.*)", out).group(1))
    return int(m.group(1)), float(m.group(2)), points


def written_arrangement(path):
    """The list a program's construct() returns, if it is written out as numbers in the file; else None."""
    with open(path) as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "construct":
            for ret in ast.walk(node):
                if isinstance(ret, ast.Return) and ret.value is not None:
                    try:
                        return ast.literal_eval(ret.value)
                    except ValueError:
                        return None
    return None


def nudge(points, rng, tries=2000):
    """Random moves of one point at a time, kept only when no distance falls below the smallest one."""
    points = [list(p) for p in points]
    m = smallest(points)[0]
    for _ in range(tries):
        i = rng.randrange(len(points))
        x, y = (min(1.0, max(0.0, v + rng.gauss(0, m / 4))) for v in points[i])
        if all(math.hypot(x - p[0], y - p[1]) >= m for j, p in enumerate(points) if j != i):
            points[i] = [x, y]
            m = smallest(points)[0]
    return points


if __name__ == "__main__":
    rng = random.Random(os.getcwd())
    mine = submit("construct.py", "the starting grid")
    board = [(int(a), float(b)) for a, b in re.findall(r"program (\d+)  practice score (-?[\d.]+)", lab("board"))]
    points = mine[2]
    if board:
        best = max(board, key=lambda p: p[1])
        lab("fetch", best[0])
        points = written_arrangement(f"sub_{best[0]}.py") or points
    with open("mine.py", "w") as f:
        f.write("def construct():\n    return " + json.dumps(nudge(points, rng)) + "\n")
    second = submit("mine.py", "a known arrangement, nudged at random")
    keep = max((mine, second), key=lambda s: s[1])
    lab("handover", keep[0], keep[1], keep[1], keep[1], "scripted stand-in: nudged the best arrangement I could see")
    print('{"result": "scripted stand-in finished", "total_cost_usd": 0.0, "num_turns": 0}')
