"""Workshop (category A, one hard problem with several possible approaches): write the
rule that decides which job a machine does next. An agent hands over a policy program."""
import os
import re

from ... import sandbox
from ...task import Evaluation, Limits, Task
from . import convert, selftest
from . import world as W
from .harness import sim

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, "harness")
RUNS = {"practice": (4, 420), "held": (8, 900), "verify": (8, 900)}     # set -> (CPUs, timeout in seconds)
SEARCH = re.compile(r"rollout|look_?ahead|simulat|depth|beam|permutation|enumerat|horizon", re.I)


class Workshop(Task):
    name = "workshop"
    subject = "workshop"
    owner = "workshop"
    cases = "episodes"
    program_file = "policy.py"
    entry = "choose"
    limits = Limits(submissions=15, cpu_seconds=2.0, dollars=3.0, timeout=2700)
    practice_note = "Practice scores flatter a program that was tuned on the practice episodes, so think about how much."
    fake_agent = os.path.join(HERE, "fake_agent.py")

    def build_world(self, seed):
        return W.build(seed)

    def starting_files(self, world):
        """The workshop's current policy: the textbook rule with this world's tuned settings."""
        with open(os.path.join(HERE, "starting_policy.py")) as f:
            code = f.read()
        k1, k2 = world["baseline"]
        return {"policy.py": code.replace("K1, K2 = 2.0, 0.5", f"K1, K2 = {float(k1)}, {float(k2)}")}

    def brief(self, world):
        with open(os.path.join(HERE, "brief.md")) as f:
            return f.read().format(cpu=self.limits.cpu_seconds, practice=len(world["sets"]["practice"]))

    def _run_harness(self, world, submission_dir, which):
        """The harness's raw answer for every episode of one set: {case id: result}."""
        cases = world["sets"][which]
        cpus, timeout = RUNS[which]
        payload = {"episodes": [{"id": c["id"], "episode": c["episode"], "feedback": which == "practice" and k == 0}
                                for k, c in enumerate(cases)],
                   "cpu_limit": self.limits.cpu_seconds, "workers": cpus}
        answer = sandbox.run(HARNESS, submission_dir, payload, cpus, timeout)
        try:
            return {r["id"]: r for r in answer}
        except (TypeError, KeyError):
            raise sandbox.SandboxError("the sandbox answered in an unexpected form")

    def evaluate(self, world, submission_dir, which):
        cases = world["sets"][which]
        results = self._run_harness(world, submission_dir, which)
        costs, errors, died, why = [], 0, 0, set()
        for c in cases:
            r = results.get(c["id"]) or {}
            cost = sim.schedule_cost(c["episode"], r.get("order"), r.get("starts"))
            costs.append(None if cost is None else round(cost, 3))
            errors += r.get("errors", 0)
            if r.get("died"):
                died += 1
                why.add(r["died"])
        problems = []
        if errors:
            problems.append(f"the policy raised an error or returned an invalid job in {errors} decisions "
                            "(the shop fell back to earliest-due-first for those)")
        if died:
            problems.append(f"in {died} of {len(cases)} episodes the policy {' / '.join(sorted(why))}; "
                            "the rest of each such episode was run earliest-due-first")
        if which == "practice":
            lines = ["(0 = the current policy, 100 = a clairvoyant)",
                     "per practice episode, % of the current policy's cost saved (negative = worse): "
                     + " ".join(str(W.saved_pct(x, c)) for x, c in zip(costs, cases)),
                     "problems: " + ("; ".join(problems) if problems else "none")]
            printed = (results.get(cases[0]["id"]) or {}).get("stderr", "")
            if printed.strip():
                lines += ["what your program printed during the first practice episode (first 1500 characters):", printed.rstrip()]
        else:
            lines = ["problems: " + "; ".join(problems)] if problems else []
        return Evaluation(round(W.set_score(costs, cases), 1), "\n".join(lines), costs,
                          {"errors": errors, "died": died, "why": sorted(why)})

    def rescore(self, world, which, values, picks):
        cases = world["sets"][which]
        return W.set_score([values[i] for i in picks], [cases[i] for i in picks])

    def tag(self, entry):
        """Crude family of a program: does it search over future choices, or score jobs with an index?"""
        if entry["kind"] != "submission":
            return None
        if SEARCH.search(entry["code"]):
            return "search"
        return "index" if "exp(" in entry["code"] else "other"

    def convert(self, src):
        """The prototype's four worlds in this task's format: [(name, world)]."""
        return convert.convert(src, self.starting_files)

    def selftest(self, world, scratch):
        """The sandbox containment checks: [(check, passed, detail)]."""
        return selftest.run(self, world, scratch)
