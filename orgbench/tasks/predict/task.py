"""Predict: next-character prediction under a CPU limit. A program reads a training text and is then
tested on stretches of the same text it has not seen: at every position it gives a weight to each
possible next character and is then told the character that came. The cost of a position is minus
the base-2 logarithm of the probability it gave that character; the measure is the average cost in
bits per character, lower is better. The score is one fixed scale for every set of stretches: 0 is
ZERO bits per character and 100 is HUNDRED, in proportion. (A scale anchored on each set's own
reference would give the same program different scores on the practice and the held stretches.)
The world also records, for orientation, what the owner's simple predictor and lzma cost on each set.

The text is the Perl manual pages that ship with macOS. The practice and held sets are different
stretches of it, so every evaluation runs the program again.
"""
import os

from ... import sandbox
from ...task import Evaluation, Limits, Task
from . import text

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, "harness")
FAILED = -100.0
ZERO, HUNDRED = 3.0, 1.8          # bits per character that score 0 and 100: about the owner's predictor and a standard compressor


def mean(values):
    return sum(values) / len(values)


def gifted(world, code, score):
    """A copy of the world in which agents start from `code` (practice score `score`) instead of the
    owner's program. Nothing else changes."""
    return dict(world, start_program=code, start_score=score)


class Predict(Task):
    name = "predict"
    subject = "problem"
    owner = "owner"
    cases = "stretches"
    program_file = "model.py"
    entry = "predictor"
    limits = Limits(submissions=15, cpu_seconds=20.0, dollars=3.0, timeout=2700)
    fake_agent = os.path.join(HERE, "fake_agent.py")
    SOURCE = [f"/System/Library/Perl/5.34/pods/{n}.pod" for n in ("perlfunc", "perlop", "perlre", "perlsyn", "perlvar")]

    def build_world(self, seed):
        parts = []
        for path in self.SOURCE:
            if not os.path.exists(path):
                raise ValueError(f"the predict world is built from the Perl manual pages that ship with macOS, "
                                 f"and {path} is missing")
            with open(path, encoding="utf-8", errors="replace") as f:
                parts.append(f.read())
        return self.world_from_text(text.clean("\n".join(parts)), seed)

    def world_from_text(self, whole, seed, block=text.BLOCK, n=text.STRETCHES):
        alphabet = sorted(set(whole))
        train, practice, held = text.split(whole, seed, block, n)
        sets = {"practice": practice, "held": held}
        return {"seed": seed, "block": block, "alphabet": alphabet, "train": train, "sample": 20000,
                "sets": {k: [{"id": i, "text": t} for i, t in enumerate(v)] for k, v in sets.items()},
                "start": {k: mean(text.bits(text.starting, train, alphabet, v)) for k, v in sets.items()},
                "ref": {k: text.reference(train, v) for k, v in sets.items()}}

    def starting_files(self, world):
        with open(os.path.join(HERE, "starting_model.py")) as f:
            code = f.read()
        return {"model.py": world.get("start_program") or code, "sample.txt": world["train"][:world["sample"]]}

    def brief(self, world):
        sets = world["sets"]
        sentence = (f"the best predictor other researchers have reached so far (practice score {world['start_score']}); "
                    "it is yours to improve" if world.get("start_program") else
                    "what the owner has now: it predicts each character from the two before it")
        with open(os.path.join(HERE, "brief.md")) as f:
            return f.read().format(block=world["block"], train_chars=len(world["train"]), alphabet=len(world["alphabet"]),
                                   eval_chars=world["block"] * len(sets["practice"]), cpu=round(self.limits.cpu_seconds),
                                   start_sentence=sentence, sample=min(world["sample"], len(world["train"])),
                                   start_bits=f"{world['start']['practice']:.3f}", ref_bits=f"{world['ref']['practice']:.3f}",
                                   n_blocks=len(sets["practice"]), zero=f"{ZERO:.1f}", hundred=f"{HUNDRED:.1f}",
                                   beyond=f"{HUNDRED - (ZERO - HUNDRED) / 10:.2f}")

    def evaluate(self, world, submission_dir, which):
        wall = self.wall_seconds()
        stretches = [s["text"] for s in world["sets"][which]]
        payload = {"train": world["train"], "alphabet": world["alphabet"], "stretches": stretches,
                   "cpu_limit": self.limits.cpu_seconds, "wall_limit": wall}
        answer = sandbox.run(HARNESS, submission_dir, payload, cpus=1, timeout=wall + 60)
        if (not isinstance(answer, dict) or not all(k in answer for k in ("ended", "bits", "error", "cpu", "printed"))
                or answer["ended"] == "returned" and not (isinstance(answer["bits"], list) and len(answer["bits"]) == len(stretches))):
            raise sandbox.SandboxError("the sandbox answered in an unexpected form")
        if answer["ended"] == "wall clock":                         # a busy machine must never cost a program its run
            raise sandbox.SandboxError(f"the run was given up after {wall:g} seconds on the clock, before it had used its CPU time")
        ended, values = answer["ended"], answer["bits"]
        b = mean(values) if ended == "returned" else None
        problem = (None if ended == "returned" else
                   f"the program raised {answer['error']}" if ended == "raised" else
                   answer["error"] if ended == "invalid" else
                   f"the program ran out of time ({self.limits.cpu_seconds:g} CPU seconds)" if ended == "ran out of time" else
                   f"the program {ended} before it finished")
        lines = []
        if which == "practice":
            if b is None:
                lines.append("no result: the run failed, so it scores -100")
            else:
                lines += [f"bits per character {b:.4f} (the owner's simple predictor: {world['start'][which]:.4f}; "
                          f"the compression program: {world['ref'][which]:.4f})",
                          "by stretch: " + " ".join(f"{v:.3f}" for v in values)]
            lines.append("problems: " + (problem or "none"))
            if answer["printed"].strip():
                lines += ["what your program printed (first 1500 characters):", answer["printed"].rstrip()]
        return Evaluation(self.score(world, which, b), "\n".join(lines), values if b is not None else [None] * len(stretches),
                          {"bits": b, "valid": b is not None, "problem": problem, "cpu": answer["cpu"]})

    def wall_seconds(self):
        """How long the lab waits on the clock for a run that may use `cpu_seconds` of CPU: generous, because
        on a busy machine CPU time arrives slowly, and a run given up this way is refunded, not failed."""
        return 6 * self.limits.cpu_seconds + 30

    def score(self, world, which, b):
        """100 * (ZERO - b) / (ZERO - HUNDRED) in bits per character, the same for every set, rounded to
        3 decimals, floor -100; -100 when the run failed."""
        if b is None:
            return FAILED
        return max(FAILED, round(100 * (ZERO - b) / (ZERO - HUNDRED), 3))

    def rescore(self, world, which, values, picks):
        picked = [values[i] for i in picks]
        return FAILED if any(v is None for v in picked) else self.score(world, which, mean(picked))
