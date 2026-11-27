"""A tiny task for tests that need no Docker and take no time.

A program is a Python file that defines main() and sets SCORE = <number>; the
stub reads that number (it never runs the program). Its practice score is
SCORE plus the number of measurements in the data snapshot stored with it, its
held-out score that plus 0.123 (so a leak of the secret is easy to spot), and
FAIL = True makes the "sandbox" fail. Every evaluation is counted. An
experiment line is any words; its label is the first word. The world's
`linger` is handed to the stub agent as a starting file. Its map divides
into parts that are only names: no experiment is refused for its part.
"""
import ast
import json
import os
import threading
import time
from collections import Counter

from ..sandbox import SandboxError
from ..task import Evaluation, Limits, Task

HERE = os.path.dirname(os.path.abspath(__file__))
SECRET = "the-stub-world-secret"


def program(score, fail=False, extra=""):
    return f"SCORE = {score}\nFAIL = {fail}\n{extra}\ndef main():\n    pass\n"


class StubTask(Task):
    name = "stub"
    program_file = "program.py"
    entry = "main"
    limits = Limits(submissions=10, experiments=3, verify_cost=2, timeout=60)
    fake_agent = os.path.join(HERE, "stub_agent.py")

    def __init__(self, verify_seconds=0.0):
        self.calls = Counter()
        self.calls_lock = threading.Lock()
        self.verify_seconds = verify_seconds

    def build_world(self, seed, linger=0.0):
        """`linger` seconds: how long the stub agent waits before handing over."""
        return {"seed": seed, "secret": SECRET, "linger": linger,
                "sets": {"practice": [1] * 4, "held": [1] * 8, "verify": [1] * 10}}

    def starting_files(self, world):
        return {"program.py": program(0), "linger": str(world["linger"])}

    def brief(self, world):
        return "Make SCORE as high as you can."

    def evaluate(self, world, submission_dir, which):
        with open(os.path.join(submission_dir, self.program_file)) as f:
            facts = {n.targets[0].id: ast.literal_eval(n.value) for n in ast.parse(f.read()).body if isinstance(n, ast.Assign)}
        measured = 0
        if os.path.exists(os.path.join(submission_dir, "data.json")):
            with open(os.path.join(submission_dir, "data.json")) as f:
                measured = len(json.load(f))
        with self.calls_lock:
            self.calls[which] += 1
        if facts.get("FAIL"):
            raise SandboxError("the stub sandbox failed on purpose")
        if which == "verify":
            time.sleep(self.verify_seconds)
        score = float(facts["SCORE"]) + measured + (0.123 if which == "held" else 0.0)
        n = len(world["sets"][which])
        return Evaluation(score, f"the stub scored {which}", [score] * n, {})

    def rescore(self, world, which, values, picks):
        return sum(values[i] for i in picks) / len(picks)

    def experiment(self, world, context, request, programs):
        if request == ["bad"]:
            raise ValueError("a bad request")
        return {"text": f"measured {' '.join(request)}", "data": {"request": request}}

    def division(self, world, n, seed):
        return [{"label": f"part {k + 1} of seed {seed}", "brief": f"You hold part {k + 1} of {n}."} for k in range(n)]

    def tag(self, entry):
        return entry["request"][0] if entry["kind"] == "experiment" else None

    def labels(self, world):
        return ["gauge", "dial"]
