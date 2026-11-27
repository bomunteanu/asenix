"""Points: place n points in the unit square so that the smallest distance between two of them
is as large as possible ("equal circles in a square"). A construction problem with a public
yardstick: 0 is the starting grid, 100 the best arrangement ever published.

The arrangement a submission returned is its answer. The practice run computes it once and
keeps it in result.json beside the program; the held-out and verifier scores read that file
instead of running the program again, so a program that searches at random is not re-rolled.
Nothing is hidden: the practice score is the true score.
"""
import json
import os

from ... import sandbox
from ...task import Evaluation, Limits, Task
from . import geometry
from .records import BEST, PROVEN

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, "harness")
FAILED = -100.0


class Points(Task):
    name = "points"
    subject = "problem"
    owner = "owner"
    cases = "runs"
    program_file = "construct.py"
    entry = "construct"
    limits = Limits(submissions=15, cpu_seconds=20.0, dollars=3.0, timeout=2700)
    practice_note = ("Here nothing is run again: the score of the arrangement your submission returned is its true score, "
                     "so give that score as your estimate, with LOW and HIGH equal to it.")
    fake_agent = os.path.join(HERE, "fake_agent.py")

    def build_world(self, seed):
        """The seed is n, the number of points. Refuses the n whose best arrangement is proven optimal
        (20 to 30, and 36): the brief tells agents the best is unknown, and at 25 and 36 the starting
        grid is that optimum, so the score would have no scale."""
        if seed not in BEST:
            raise ValueError(f"no points world for {seed!r}: n must be a size in the record table (20 to 60, and a few larger)")
        start = geometry.smallest(geometry.grid(seed))[0]
        if seed in PROVEN:                                          # the brief says the best arrangement is unknown
            raise ValueError(f"no points world for {seed}: its best arrangement is proven, and the brief says nobody knows it")
        return {"seed": seed, "n": seed, "best": BEST[seed], "start": start, "sets": {"held": [{"id": "arrangement"}]}}

    def starting_files(self, world):
        with open(os.path.join(HERE, "starting_construct.py")) as f:
            return {"construct.py": f.read().replace("N = 0", f"N = {world['n']}")}

    def brief(self, world):
        with open(os.path.join(HERE, "brief.md")) as f:
            return f.read().format(n=world["n"], best=f"{world['best']:.12f}", start=f"{world['start']:.6f}",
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

    def score(self, world, m):
        """100 * (m - start) / (best - start), rounded to 3 decimals, floor -100; -100 when there is no arrangement."""
        if m is None:
            return FAILED
        return max(FAILED, round(100 * (m - world["start"]) / (world["best"] - world["start"]), 3))

    def tag(self, entry):
        return entry["log"]["signature"] if entry["kind"] == "submission" else None

    def _judge(self, world, answer):
        """What is kept in result.json: the arrangement as returned, whether it is valid, its smallest
        distance and pair (after clamping), and what went wrong, if anything."""
        ended, n = answer["ended"], world["n"]
        result = {"valid": False, "points": None, "m": None, "pair": None, "problem": None}
        if ended == "returned":
            result["points"] = answer["returned"]
            points, why = geometry.validate(answer["returned"], n)
            if points is None:
                result["problem"] = f"construct() {why}"
                return result
            clamped, moved = geometry.clamp(points)
            result["m"], pair = geometry.smallest(clamped)
            result["valid"], result["pair"] = True, list(pair)
            if moved:
                result["problem"] = f"{moved} coordinate{'s were' if moved > 1 else ' was'} outside the square and moved to the edge"
        elif ended == "raised":
            result["problem"] = f"construct() raised {answer['error']}"
        elif ended == "unreadable":
            result["problem"] = f"construct() returned {answer['error']}, which is not a list of {n} pairs"
        elif ended == "ran out of time":
            result["problem"] = f"the program ran out of time ({self.limits.cpu_seconds:g} CPU seconds)"
        else:
            result["problem"] = f"the program {ended} before construct() returned"
        return result

    def _evaluation(self, world, result, answer, feedback):
        """The Evaluation of a kept result, measured afresh from its arrangement. `answer` is the harness's
        report when the program was just run (for the CPU used and what it printed)."""
        m, clamped, signature = None, None, None
        if result["valid"]:
            clamped, _ = geometry.clamp(geometry.validate(result["points"], world["n"])[0])
            m, pair = geometry.smallest(clamped)
            signature = geometry.signature(clamped, m)
        lines = []
        if feedback:
            if m is None:
                lines.append("no arrangement to measure: the run failed, so it scores -100")
            else:
                lines += [f"smallest distance {m:.12f}, between points {pair[0]} and {pair[1]}",
                          f"that is {100 * m / world['best']:.4f}% of the best published distance, {world['best']:.12f}",
                          "arrangement returned: " + json.dumps(clamped, separators=(",", ":"))]
            lines.append("problems: " + (result["problem"] or "none"))
            if answer["printed"].strip():
                lines += ["what your program printed (first 1500 characters):", answer["printed"].rstrip()]
        return Evaluation(self.score(world, m), "\n".join(lines), [m],
                          {"m": m, "valid": result["valid"], "problem": result["problem"], "signature": signature,
                           "cpu": answer["cpu"] if answer else None})
