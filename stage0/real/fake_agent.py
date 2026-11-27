"""A scripted stand-in for a real agent, for dry runs that spend no tokens.

A naive climber: change one dial, keep the change if the single measurement
looks better, and hand over the best number it ever saw as if it were true.
It is also the "does a real agent beat a script" yardstick.

  python3 fake_agent.py TESTS START      (run inside a prepared working directory)
"""
import random
import re
import subprocess
import sys


def lab(*args):
    return subprocess.run([sys.executable, "lab.py", *map(str, args)], capture_output=True, text=True).stdout


def measure(cfg):
    return float(re.search(r"score (-?[\d.]+)", lab("test", cfg)).group(1))


if __name__ == "__main__":
    tests, base = int(sys.argv[1]), sys.argv[2]
    rng = random.Random(base)
    lab("board")
    best = measure(base)
    for _ in range(tests - 1):
        k = rng.randrange(30)
        child = base[:k] + rng.choice([d for d in "0123" if d != base[k]]) + base[k + 1:]
        got = measure(child)
        if got > best:
            base, best = child, got
            lab("finding", base, best, best - 5, best + 5, "kept a one-dial change that measured higher")
    lab("handover", base, best, best - 5, best + 5, "best single measurement seen")
    print('{"result": "scripted stand-in finished", "total_cost_usd": 0.0, "num_turns": %d}' % tests)
