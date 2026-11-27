"""The scripted stand-in for the stub task: submits one program with a score that depends on
its folder, takes the best program on its board, waits as long as its `linger` file says
(so a test can interrupt a run midway), and hands the best program over."""
import os
import random
import re
import subprocess
import sys
import time


def lab(*args):
    p = subprocess.run([sys.executable, "lab.py", *map(str, args)], capture_output=True, text=True)
    return p.stdout + p.stderr


if __name__ == "__main__":
    score = random.Random(os.getcwd()).randrange(1, 90)
    with open("mine.py", "w") as f:
        f.write(f"SCORE = {score}\nFAIL = False\n\ndef main():\n    pass\n")
    m = re.search(r"submission (\d+): practice score (-?[\d.]+)", lab("submit", "mine.py", "a stub program"))
    best = (int(m.group(1)), float(m.group(2)))
    for m in re.finditer(r"program (\d+)  practice score (-?[\d.]+)", lab("board")):
        if float(m.group(2)) > best[1]:
            lab("fetch", m.group(1))
            best = (int(m.group(1)), float(m.group(2)))
    with open("linger") as f:
        time.sleep(float(f.read()))
    lab("handover", best[0], best[1], best[1] - 5, best[1] + 5, "stub hand-over")
    print('{"result": "stub finished", "total_cost_usd": 0.0, "num_turns": 0}')
