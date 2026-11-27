"""A scripted stand-in for a real agent on the sequences task, for runs that spend no tokens.

It submits the starting program, fetches the best program on its board, improves that
program's sequence (or the one its own submission returned, when the fetched program
holds no sequence) by single sign flips that lower the energy, submits a program that
returns the result, and hands over the better of its two submissions.
It reads sequences out of program text and never runs an agent's program.
Run inside a prepared agent folder.
"""
import ast
import json
import os
import random
import re
import subprocess
import sys

from labs import energy, text, validate


def lab(*args):
    p = subprocess.run([sys.executable, "lab.py", *map(str, args)], capture_output=True, text=True)
    return p.stdout + p.stderr


def submit(path, note):
    """(submission id, score, the sequence it returned as + and - text)."""
    out = lab("submit", path, note)
    m = re.search(r"submission (\d+): practice score (-?[\d.]+)", out)
    if not m:
        sys.exit(out)
    seq = re.search(r"sequence returned: ([+-]+)", out).group(1)
    return int(m.group(1)), float(m.group(2)), seq


def written_sequence(path):
    """The value a program's construct() returns, if it is written out in the file; else None."""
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


def improve(seq, rng, tries=3000):
    """Single sign flips at random places, each kept only when it lowers the energy."""
    seq = list(seq)
    e = energy(seq)
    for _ in range(tries):
        i = rng.randrange(len(seq))
        seq[i] = -seq[i]
        flipped = energy(seq)
        if flipped < e:
            e = flipped
        else:
            seq[i] = -seq[i]
    return seq


if __name__ == "__main__":
    rng = random.Random(os.getcwd())
    mine = submit("construct.py", "the starting pattern")
    board = [(int(a), float(b)) for a, b in re.findall(r"program (\d+)  practice score (-?[\d.]+)", lab("board"))]
    n = len(mine[2])
    seq = validate(mine[2], n)[0]
    if board:
        best = max(board, key=lambda p: p[1])
        lab("fetch", best[0])
        seq = validate(written_sequence(f"sub_{best[0]}.py"), n)[0] or seq
    with open("mine.py", "w") as f:
        f.write("def construct():\n    return " + json.dumps(text(improve(seq, rng))) + "\n")
    second = submit("mine.py", "a known sequence, improved by single sign flips")
    keep = max((mine, second), key=lambda s: s[1])
    lab("handover", keep[0], keep[1], keep[1], keep[1], "scripted stand-in: improved the best sequence I could see by sign flips")
    print('{"result": "scripted stand-in finished", "total_cost_usd": 0.0, "num_turns": 0}')
