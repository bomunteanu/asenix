"""A scripted stand-in for a real agent on the workshop, for runs that spend no tokens.

It uses the lab exactly as an agent would, through `python3 lab.py`. It tries
two other settings of the textbook rule (which ones depends on its folder, so
agents differ), fetches the best program on the board if that beats its own,
asks the verifier when there is one, and hands over the best program it knows.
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


if __name__ == "__main__":
    rng = random.Random(os.getcwd())
    with open("policy.py") as f:
        base = f.read()
    best = None
    for name in ("v1.py", "v2.py"):
        k1, k2 = rng.choice((1.0, 2.0, 4.0, 6.0)), rng.choice((0.15, 0.25, 0.5, 1.0))
        with open(name, "w") as f:
            f.write(re.sub(r"K1, K2 = [\d.]+, [\d.]+", f"K1, K2 = {k1}, {k2}", base))
        out = lab("submit", name, f"textbook rule with settings {k1}, {k2}")
        m = re.search(r"submission (\d+): practice score (-?[\d.]+)", out)
        if m and (best is None or float(m.group(2)) > best[1]):
            best = (int(m.group(1)), float(m.group(2)))
    for m in re.finditer(r"program (\d+)  practice score (-?[\d.]+)", lab("board")):
        if best is None or float(m.group(2)) > best[1]:
            lab("fetch", m.group(1))
            best = (int(m.group(1)), float(m.group(2)))
    if best is None:
        sys.exit("no submission was scored")
    if "verification uses" in lab("status"):
        sys.stderr.write(lab("verify", best[0]))
    lab("handover", best[0], best[1] - 2, best[1] - 10, best[1] + 6, "scripted stand-in: tried two settings of the textbook rule")
    print('{"result": "scripted stand-in finished", "total_cost_usd": 0.0, "num_turns": 0}')
