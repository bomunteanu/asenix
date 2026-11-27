"""A scripted stand-in for a real agent on the machine tasks, for runs that spend no tokens.

  python3 stand_in.py gauges|labs|staircase        (run inside a prepared agent folder)

It uses the lab only through `python3 lab.py`, as an agent would. It measures where the
work is: the gauges with the fewest measurements on its board, its own lab (all four labs
when it holds the whole budget), or the first stage its programs do not pass yet. Then it
saves data.json, writes a program that pastes in the generic fitter (fit.py) and fits it to
data.json when loaded, submits it, and hands over the best program it knows.
"""
import ast
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KNOBS = {"gauges": [f"k{i}" for i in range(1, 17)], "labs": ["k1", "k2", "k3", "k4"],
         "staircase": [f"k{i}" for i in range(1, 13)]}

# What each task's program does with data.json, after the fitter (fit, apply) and MEANS.
PROGRAMS = {
    "gauges": '''
MODELS = []
for g in range(len(MEANS)):
    rows = [m for m in DATA if m.get("gauge") == g + 1]
    MODELS.append(fit([m["settings"] for m in rows], [m["reading"] for m in rows], KNOBS) if len(rows) >= 10 else None)


def predict(settings):
    return [apply(m, settings) if m else MEANS[g] for g, m in enumerate(MODELS)]
''',
    "labs": '''
MODEL = fit([m["settings"] for m in DATA], [m["reading"] for m in DATA], KNOBS + ["c1", "c2"]) if len(DATA) >= 10 else None


def predict(settings):
    return [apply(MODEL, settings) if MODEL else MEANS[0]]
''',
    "staircase": '''
def carried(y):
    return min(10.0, max(0.0, 5.0 + (y - 50.0) / 4.0))


def chain(models, x):
    y = []
    for s, m in enumerate(models):
        y.append(apply(m, x if s == 0 else dict(x, u=carried(y[-1]))))
    return y


MODELS = []
for s in range(len(MEANS)):
    rows = [m for m in DATA if m.get("stage") == s + 1]
    if len(rows) < 10:
        break
    xs = [m["settings"] if s == 0 else dict(m["settings"], u=carried(chain(MODELS, m["settings"])[-1])) for m in rows]
    MODELS.append(fit(xs, [m["reading"] for m in rows], ["k%d" % (2 * s + 1), "k%d" % (2 * s + 2)] + (["u"] if s else [])))


def predict(settings):
    y = chain(MODELS, settings)
    return y + MEANS[len(y):]
''',
}


def lab(*args):
    p = subprocess.run([sys.executable, "lab.py", *map(str, args)], capture_output=True, text=True)
    return p.stdout + p.stderr


def left(what):
    return int(re.search(what + r" left: (\d+)", lab("status")).group(1))


def counts():
    line = re.search(r"measurements so far: (.*)", lab("board")).group(1)
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"([a-z]+ \d+): (\d+)", line)}


def measure(lines):
    with open("design.txt", "w") as f:
        f.write("\n".join(lines) + "\n")
    lab("experiment", "design.txt")


def knobs(task, rng):
    return " ".join(f"{k}={rng.uniform(0, 10):.2f}" for k in KNOBS[task])


def submit(task, means, n):
    """Save data.json, write a program fitted to it, submit it: (id, practice score, practice score of each
    gauge, lab or stage in order, None where it holds too few measurements)."""
    lab("data")
    with open(os.path.join(HERE, "fit.py")) as f:
        code = f.read()
    code += f"\nimport json\nMEANS = {means}\nKNOBS = {KNOBS[task]}\n"
    code += "try:\n    with open('data.json') as f:\n        DATA = json.load(f)\nexcept (OSError, ValueError):\n    DATA = []\n"
    code += PROGRAMS[task]
    with open(f"v{n}.py", "w") as f:
        f.write(code)
    out = lab("submit", f"v{n}.py", f"generic fitter on every measurement I can see, version {n}")
    m = re.search(r"submission (\d+): practice score (-?[\d.]+)", out)
    if not m:
        sys.exit(out)
    per = [float(v) if v else None for v in re.findall(r"(?:gauge|lab|stage) \d+: (?:(-?[\d.]+) from|no score)", out)]
    return int(m.group(1)), float(m.group(2)), per


if __name__ == "__main__":
    task = sys.argv[1]
    rng = random.Random(os.getcwd())
    with open("predictor.py") as f:
        means = next(ast.literal_eval(n.value) for n in ast.parse(f.read()).body
                     if isinstance(n, ast.Assign) and n.targets[0].id == "MEANS")
    budget = left("experiments")
    if task == "gauges":
        per_gauge = 20 if budget < 240 else budget // 12
        seen = list(counts().items())
        rng.shuffle(seen)                            # agents running side by side see the same counts: break ties at random
        targets = sorted(seen, key=lambda kv: kv[1])[:budget // per_gauge]
        measure([f"gauge={label.split()[1]} {knobs(task, rng)}" for label, _ in targets for _ in range(per_gauge)])
        best = submit(task, means, 1)[:2]
    elif task == "labs":
        spread = budget >= 160                       # the whole budget: all four labs
        measure([("lab=%d " % (k % 4 + 1) if spread else "") + knobs(task, rng) for k in range(budget)])
        best = submit(task, means, 1)[:2]
    else:
        sid, score, per = submit(task, means, 1)
        best, n = (sid, score), 1
        while left("experiments") > 0 and left("submissions") > 1:
            passed = next((s for s, v in enumerate(per) if (v or 0) < 80), len(per))
            stage = min(len(per), passed + 1)
            measure([f"stage={stage} {knobs(task, rng)}" for _ in range(min(15, left("experiments")))])
            n += 1
            sid, score, per = submit(task, means, n)
            if score > best[1]:
                best = (sid, score)
    for m in re.finditer(r"program (\d+)  practice score (-?[\d.]+)", lab("board")):
        if float(m.group(2)) > best[1]:
            lab("fetch", m.group(1))
            best = (int(m.group(1)), float(m.group(2)))
    lab("handover", best[0], best[1] - 2, best[1] - 10, best[1] + 6, "scripted stand-in: generic fitter on the data I could see")
    print('{"result": "scripted stand-in finished", "total_cost_usd": 0.0, "num_turns": 0}')
