"""Sequences: find a sequence of n values +1 or -1 whose energy, the sum of the squares of its
aperiodic autocorrelations, is as low as possible (the low-autocorrelation binary sequence
problem). A construction problem with a public yardstick: 0 is the starting pattern, 100 the
best sequence ever published, in proportion to the merit factor n^2 / (2E).

The sequence a submission returned is its answer. The practice run computes it once and
keeps it in result.json beside the program; the held-out and verifier scores read that file
instead of running the program again, so a program that searches at random is not re-rolled.
Nothing is hidden: the practice score is the true score.
"""
import json
import os

from ... import sandbox
from ...task import Evaluation, Limits, Task
from . import labs
from .records import BEST

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, "harness")
FAILED = -100.0


class Sequences(Task):
    name = "sequences"
    subject = "problem"
    owner = "owner"
    cases = "runs"
    program_file = "construct.py"
    entry = "construct"
    limits = Limits(submissions=15, cpu_seconds=20.0, dollars=3.0, timeout=2700)
    practice_note = ("Here nothing is run again: the score of the sequence your submission returned is its true score, "
                     "so give that score as your estimate, with LOW and HIGH equal to it.")
    fake_agent = os.path.join(HERE, "fake_agent.py")

    def build_world(self, seed):
        """The seed is n, the length of the sequence; it must be a length in the record table."""
        if seed not in BEST:
            raise ValueError(f"no sequences world for {seed!r}: n must be a length in the record table "
                             f"({', '.join(map(str, sorted(BEST)))})")
        return {"seed": seed, "n": seed, "best": BEST[seed], "start": labs.energy(labs.start(seed)),
                "sets": {"held": [{"id": "sequence"}]}}

    def starting_files(self, world):
        with open(os.path.join(HERE, "starting_construct.py")) as f:
            return {"construct.py": f.read().replace("N = 0", f"N = {world['n']}")}

    def brief(self, world):
        n, best, start = world["n"], world["best"], world["start"]
        with open(os.path.join(HERE, "brief.md")) as f:
            return f.read().format(n=n, n1=n - 1, best=f"{best:d}", best_f=f"{labs.merit(n, best):.4f}",
                                   start=f"{start:d}", start_f=f"{labs.merit(n, start):.4f}",
                                   cpu=round(self.limits.cpu_seconds))

    def evaluate(self, world, submission_dir, which):
        path = os.path.join(submission_dir, "result.json")
        if which != "practice" and os.path.exists(path):
            with open(path) as f:
                result = json.load(f)
            return self._evaluation(world, result, None, None)
        wall = self.wall_seconds()
        answer = sandbox.run(HARNESS, submission_dir, {"cpu_limit": self.limits.cpu_seconds, "wall_limit": wall}, cpus=1,
                             timeout=wall + 60)
        if not isinstance(answer, dict) or not all(k in answer for k in ("ended", "returned", "error", "cpu", "printed")):
            raise sandbox.SandboxError("the sandbox answered in an unexpected form")
        if answer["ended"] == "wall clock":                         # a busy machine must never cost a program its run
            raise sandbox.SandboxError(f"the run was given up after {wall:g} seconds on the clock, before it had used its CPU time")
        result = self._judge(world, answer)
        with open(path, "w") as f:
            json.dump(result, f)
        return self._evaluation(world, result, answer, which == "practice")

    def wall_seconds(self):
        """How long the lab waits on the clock for a run that may use `cpu_seconds` of CPU: generous, because
        on a busy machine CPU time arrives slowly, and a run given up this way is refunded, not failed."""
        return 6 * self.limits.cpu_seconds + 30

    def rescore(self, world, which, values, picks):
        return self.score(world, values[0])

    def score(self, world, e):
        """100 * (F - F_start) / (F_best - F_start) in merit factors F = n^2 / (2E), rounded to 3 decimals,
        floor -100; -100 when there is no sequence."""
        if e is None:
            return FAILED
        n = world["n"]
        f, f_best, f_start = labs.merit(n, e), labs.merit(n, world["best"]), labs.merit(n, world["start"])
        return max(FAILED, round(100 * (f - f_start) / (f_best - f_start), 3))

    def tag(self, entry):
        return entry["log"]["signature"] if entry["kind"] == "submission" else None

    def _judge(self, world, answer):
        """What is kept in result.json: the sequence as its + and - text (or what was returned, when that is
        not a sequence), whether it is valid, its energy, and what went wrong, if anything."""
        ended, n = answer["ended"], world["n"]
        result = {"valid": False, "sequence": None, "e": None, "problem": None}
        if ended == "returned":
            result["sequence"] = answer["returned"]
            seq, why = labs.validate(answer["returned"], n)
            if seq is None:
                result["problem"] = f"construct() {why}"
                return result
            result["sequence"], result["e"], result["valid"] = labs.text(seq), labs.energy(seq), True
        elif ended == "raised":
            result["problem"] = f"construct() raised {answer['error']}"
        elif ended == "unreadable":
            result["problem"] = (f"construct() returned {answer['error']}, which is not a list of {n} integers, each 1 or -1, "
                                 f"or a string of {n} characters, each + or -")
        elif ended == "ran out of time":
            result["problem"] = f"the program ran out of time ({self.limits.cpu_seconds:g} CPU seconds)"
        else:
            result["problem"] = f"the program {ended} before construct() returned"
        return result

    def _evaluation(self, world, result, answer, feedback):
        """The Evaluation of a kept result, measured afresh from its sequence. `answer` is the harness's
        report when the program was just run (for the CPU used and what it printed)."""
        n, e, f, signature = world["n"], None, None, None
        if result["valid"]:
            seq = labs.validate(result["sequence"], n)[0]
            e = labs.energy(seq)
            f = labs.merit(n, e)
            signature = labs.signature(seq, e)
        lines = []
        if feedback:
            if e is None:
                lines.append("no sequence to measure: the run failed, so it scores -100")
            else:
                f_best = labs.merit(n, world["best"])
                lines += [f"energy {e}, merit factor {f:.4f}",
                          f"that is {100 * f / f_best:.2f}% of the best published merit factor, {f_best:.4f} (energy {world['best']})",
                          "sequence returned: " + labs.text(seq)]
            lines.append("problems: " + (result["problem"] or "none"))
            if answer["printed"].strip():
                lines += ["what your program printed (first 1500 characters):", answer["printed"].rstrip()]
        return Evaluation(self.score(world, e), "\n".join(lines), [e],
                          {"e": e, "f": f, "valid": result["valid"], "problem": result["problem"], "signature": signature,
                           "cpu": answer["cpu"] if answer else None})
