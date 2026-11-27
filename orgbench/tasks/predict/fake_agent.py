"""A scripted stand-in for a real agent on the predict task, for runs that spend no tokens.

It submits model.py as it is, fetches the best program on its board, writes a variant of the
program it then holds in which the starting model's two smoothing constants (K1 and K2) take a
value drawn at random, submits it, and hands over the better of its two submissions. If the
constants cannot be found, it submits the program unchanged. It never runs an agent's program.
Run inside a prepared agent folder.
"""
import os
import random
import re
import subprocess
import sys


def lab(*args):
    p = subprocess.run([sys.executable, "lab.py", *map(str, args)], capture_output=True, text=True)
    return p.stdout + p.stderr


def submit(path, note):
    """(submission id, practice score)."""
    out = lab("submit", path, note)
    m = re.search(r"submission (\d+): practice score (-?[\d.]+)", out)
    if not m:
        sys.exit(out)
    return int(m.group(1)), float(m.group(2))


if __name__ == "__main__":
    rng = random.Random(os.getcwd())
    mine = submit("model.py", "the program I was given")
    board = [(int(a), float(b)) for a, b in re.findall(r"program (\d+)  practice score (-?[\d.]+)", lab("board"))]
    path = "model.py"
    if board:
        best = max(board, key=lambda p: p[1])
        lab("fetch", best[0])
        path = f"sub_{best[0]}.py"
    with open(path) as f:
        code = f.read()
    k = rng.choice((0.5, 1, 3, 5))
    variant, found = re.subn(r"^(K[12]) = \S+", rf"\g<1> = {k}", code, flags=re.M)
    with open("mine.py", "w") as f:
        f.write(variant if found == 2 else code)
    second = submit("mine.py", f"both smoothing constants set to {k}" if found == 2 else "the best program I could see, unchanged")
    keep = max((mine, second), key=lambda s: s[1])
    lab("handover", keep[0], keep[1], keep[1] - 5, keep[1] + 5, "scripted stand-in: tried another value of the smoothing constants")
    print('{"result": "scripted stand-in finished", "total_cost_usd": 0.0, "num_turns": 0}')
