"""A scripted stand-in for a real agent, for dry runs that spend no tokens.

It tries two other settings of the textbook rule, then (if a board is shared)
fetches the best listed program, and hands over the best thing it knows.
Run inside a prepared working folder.
"""
import re
import subprocess
import sys


def lab(*args):
    p = subprocess.run([sys.executable, "lab.py", *map(str, args)], capture_output=True, text=True)
    return p.stdout + p.stderr


if __name__ == "__main__":
    base = open("policy.py").read()
    best = None
    for name, k1, k2 in (("v1.py", 4.0, 0.5), ("v2.py", 4.0, 0.25)):
        open(name, "w").write(re.sub(r"K1, K2 = [\d.]+, [\d.]+", f"K1, K2 = {k1}, {k2}", base))
        out = lab("submit", name, f"textbook rule with settings {k1}, {k2}")
        m = re.search(r"submission (\d+): practice score (-?[\d.]+)", out)
        if m and (best is None or float(m.group(2)) > best[1]):
            best = (int(m.group(1)), float(m.group(2)))
    board = lab("board")
    for m in re.finditer(r"program (\d+)  practice score (-?[\d.]+)", board):
        if best is None or float(m.group(2)) > best[1]:
            lab("fetch", m.group(1))
            best = (int(m.group(1)), float(m.group(2)))
    checked = lab("verify", best[0])                 # refused or unknown where there is no verifier
    sys.stderr.write(checked + lab("verify", best[0]) + lab("board")[:600])
    lab("handover", best[0], best[1] - 2, best[1] - 10, best[1] + 6, "scripted stand-in: tried two settings of the textbook rule")
    print('{"result": "scripted stand-in finished", "total_cost_usd": 0.0, "num_turns": 4}')
