"""What the three machine tasks share: one generator of hidden machines, one harness, one score.

A machine has knobs (values 0 to 10) and gauges. Each gauge follows a hidden rule
(rules.py) and is read with Gaussian noise. An agent hands over a program defining
predict(settings), which returns one reading per gauge. A gauge's score on a set of
settings is 100 * (1 - mean squared error / variance of the true readings), against the
noise-free truth, floor -100; a program's score is the mean over gauges. The starting
program predicts each gauge's average and scores 0; the true rule scores 100. That is
the held-out score and the verifier's.

The practice score shown to agents must not leak the hidden rules, so it is not
measured against the truth at all: it is a cross-validation of the program on the
measurements it was submitted with (`practice`). Each label (gauge, lab or stage) is
scored on its held-back readings; a label with fewer than MIN_SCORED measurements
counts as 0, and the score is the mean over all the task's labels.

The tasks differ only in structure; each subclass says how its world is drawn, what
an experiment line means, and what its agents are told.
"""
import json
import math
import os
import random
import shutil
import tempfile

from ... import sandbox
from ...task import Evaluation, Task
from . import calibrate, rules

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, "harness")
SIZES = {"held": 3000, "verify": 1600}
NOISE = 1.0                      # standard deviation of a reading's noise: a tenth of a gauge's spread
FOLDS = 4                        # the practice score hides a quarter of the measurements at a time
MIN_SCORED = 8                   # a label with fewer measurements has no practice score and counts as 0


class MachineTask(Task):
    subject = "machine"
    owner = "plant"
    cases = "settings"
    program_file = "predictor.py"
    entry = "predict"
    practice_note = ("A practice score covers only what you hold measurements for, while the fresh settings cover "
                     "everything, so think about how far your program will carry.")

    # ── what each machine task provides ──
    def draw_rules(self, seed):
        """The hidden part of the world for this seed: a dict with at least "knobs" and "rules"."""
        raise NotImplementedError

    def draw_settings(self, world, rng, k):
        """The k-th test setting of a set: a dict of the inputs predict() receives."""
        return {n: round(rng.uniform(0, 10), 3) for n in world["knobs"]}

    def truth(self, world, settings):
        """The noise-free reading of every gauge."""
        return [rules.value(r, settings) for r in world["rules"]]

    def measure(self, world, context, fields, programs):
        """One experiment from its key=value fields: (line shown to the agent, measurement for data.json)."""
        raise NotImplementedError

    def label(self, m):
        """The label of a measurement (an entry of data.json): one of `labels`."""
        raise NotImplementedError

    def output(self, m):
        """Which of predict()'s readings a measurement reads."""
        raise NotImplementedError

    def scored(self, world, p):
        """A valid prediction (a list of finite readings) in the units it is scored in."""
        return p

    # ── shared ──
    def build_world(self, seed):
        world = dict(self.draw_rules(seed), task=self.name, seed=seed, noise=NOISE)
        world["sets"] = {}
        for which, n in SIZES.items():
            rng = random.Random(f"{self.name}:{seed}:{which}")
            cases = []
            for k in range(n):
                x = self.draw_settings(world, rng, k)
                cases.append({"id": k, "settings": x, "truth": [round(y, 4) for y in self.truth(world, x)]})
            world["sets"][which] = cases
        held = world["sets"]["held"]
        world["start"] = [round(sum(c["truth"][g] for c in held) / len(held), 3) for g in range(len(held[0]["truth"]))]
        return world

    def starting_files(self, world):
        with open(os.path.join(HERE, "starting_predictor.py")) as f:
            code = f.read()
        return {"predictor.py": code.replace("MEANS = []", f"MEANS = {world['start']}")}

    def brief(self, world):
        with open(os.path.join(HERE, f"brief_{self.name}.md")) as f:
            return f.read().format(**self.brief_facts(world), cpu=round(self.limits.cpu_seconds), noise=world["noise"],
                                   least=MIN_SCORED)

    def brief_facts(self, world):
        return {}

    def evaluate(self, world, submission_dir, which):
        if which == "practice":
            return self.practice(world, submission_dir)
        cases = world["sets"][which]
        raw, died, _ = self._predict(submission_dir, [c["settings"] for c in cases])
        values, invalid = self._clean(world, raw, len(cases))
        per_gauge = self.gauge_scores(world, which, values, range(len(cases)))
        problems = _problems(died, len(raw), invalid, len(cases), len(world["start"]))
        return Evaluation(round(sum(per_gauge) / len(per_gauge), 1), "problems: " + "; ".join(problems) if problems else "",
                          [[round(v, 4) for v in p] for p in values],
                          {"gauges": [round(s, 1) for s in per_gauge], "invalid": invalid, "died": died})

    def practice(self, world, submission_dir):
        """The practice score: the program cross-validated on the measurements stored with it (`cross_check`),
        each label scored on its own held-back readings. Nothing here is compared with the truth."""
        data, predicted, after, log = self.cross_check(world, submission_dir)
        scores, counts = [], []
        for label in self.labels(world):
            mine = [m for m in data if self.label(m) == label]
            counts.append(len(mine))
            scores.append(round(rules.score([predicted[m["n"]][self.output(m)] for m in mine], [m["reading"] for m in mine]), 1)
                          if len(mine) >= MIN_SCORED else None)
        lines = [f"(checked on the {len(data)} measurements you hold, each hidden once: 0 = predicting each reading's "
                 "average, 100 = predicting the hidden readings exactly)",
                 "; ".join(f"{label}: {s:.1f} from {n} measurements" if s is not None else f"{label}: no score, {n} measurements"
                           for label, s, n in zip(self.labels(world), scores, counts))]
        return Evaluation(round(sum(s or 0.0 for s in scores) / len(scores), 1), "\n".join(lines + after),
                          [predicted[m["n"]][self.output(m)] for m in sorted(data, key=lambda m: m["n"])],
                          {"labels": scores, "counts": counts, **log})

    def cross_check(self, world, submission_dir):
        """The program's prediction for each measurement stored with it, made without that measurement: for each
        fold, the program is loaded (in a container of its own) with a data.json lacking that fold and asked about
        the fold's settings. Returns (the measurements, {n: cleaned prediction}, the feedback lines on problems and
        on what the program printed, {"invalid": count, "died": why or None})."""
        snapshot = os.path.join(submission_dir, "data.json")
        data = []
        if os.path.exists(snapshot):
            with open(snapshot) as f:
                data = json.load(f)
        fold = self.folds(data)
        predicted, problems, printed, invalid, died = {}, [], "", 0, None
        with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(submission_dir))) as tmp:
            for k in range(FOLDS):
                hidden = [m for m in data if fold.get(m["n"]) == k]
                if not hidden:
                    continue
                where = os.path.join(tmp, str(k))
                os.makedirs(where)
                shutil.copy(os.path.join(submission_dir, self.program_file), where)
                with open(os.path.join(where, "data.json"), "w") as f:
                    json.dump([m for m in data if fold.get(m["n"]) != k], f)
                raw, gone, out = self._predict(where, [m["settings"] for m in hidden])
                values, bad = self._clean(world, raw, len(hidden))
                printed, invalid, died = printed or out, invalid + bad, died or gone
                problems += [f"with fold {k + 1} hidden: {p}" for p in _problems(gone, len(raw), bad, len(hidden), len(world["start"]))]
                for m, p in zip(hidden, values):
                    predicted[m["n"]] = p
        after = ["problems: " + ("; ".join(problems) if problems else "none")]
        if printed.strip():
            after += ["what your program printed while it was loaded the first time (first 1500 characters):", printed.rstrip()]
        return data, predicted, after, {"invalid": invalid, "died": died}

    def folds(self, data):
        """Each measurement's fold, by its number n: within each label, sorted by n, the i-th goes to fold i mod FOLDS."""
        fold, seen = {}, {}
        for m in sorted(data, key=lambda m: m["n"]):
            label = self.label(m)
            fold[m["n"]] = seen.get(label, 0) % FOLDS
            seen[label] = seen.get(label, 0) + 1
        return fold

    def _predict(self, folder, settings):
        """Load the program in `folder` in the sandbox and ask it about each setting: (raw answers, why it died, printed)."""
        answer = sandbox.run(HARNESS, folder, {"settings": settings, "cpu_limit": self.limits.cpu_seconds},
                             cpus=2, timeout=120 + 3 * self.limits.cpu_seconds)
        try:
            return answer["predictions"], answer["died"], answer["printed"]
        except (TypeError, KeyError):
            raise sandbox.SandboxError("the sandbox answered in an unexpected form")

    def _clean(self, world, raw, n):
        """n predictions, each a list of finite readings; a missing or broken one becomes the averages. Also the count of those."""
        values, invalid = [], 0
        for k in range(n):
            p = _readings(raw[k] if k < len(raw) else None, len(world["start"]))
            if p is None:
                invalid += 1
                p = list(world["start"])
            else:
                p = self.scored(world, p)
            values.append(p)
        return values, invalid

    def gauge_scores(self, world, which, values, picks):
        cases = world["sets"][which]
        return [rules.score([values[i][g] for i in picks], [cases[i]["truth"][g] for i in picks])
                for g in range(len(world["start"]))]

    def rescore(self, world, which, values, picks):
        per_gauge = self.gauge_scores(world, which, values, picks)
        return sum(per_gauge) / len(per_gauge)

    def experiment(self, world, context, request, programs):
        fields = {}
        for word in request:
            key, sep, val = word.partition("=")
            if not sep:
                raise ValueError(f"'{word}' is not of the form name=value")
            try:
                fields[key] = float(val)
            except ValueError:
                raise ValueError(f"'{word}': {val} is not a number")
        text, data = self.measure(world, context, fields, programs)
        return {"text": text, "data": data}

    def knob_settings(self, world, fields, allowed):
        """All knobs, at 5 unless set; refuses names it does not know and values outside 0 to 10."""
        unknown = sorted(set(fields) - set(world["knobs"]) - set(allowed))
        if unknown:
            raise ValueError(f"unknown name(s): {', '.join(unknown)}")
        for k in world["knobs"]:
            if k in fields and not 0 <= fields[k] <= 10:
                raise ValueError(f"{k} must be between 0 and 10")
        return {k: fields.get(k, 5.0) for k in world["knobs"]}

    def reading(self, world, true_value):
        return round(true_value + random.gauss(0.0, world["noise"]), 3)

    def calibration(self, world, rng):
        """Scripted efforts on one world: {scenario: score}. See calibrate.py."""
        raise NotImplementedError

    def calibrate(self, seeds):
        """The calibration table over worlds of seeds 1 to `seeds`, as text."""
        return calibrate.run(self, seeds)


def _problems(died, answered, invalid, asked, n_gauges):
    out = []
    if died:
        out.append(f"the program {died} after {answered} of {asked} settings")
    if invalid:
        out.append(f"{invalid} of {asked} predictions were missing or not {n_gauges} finite numbers; "
                   "the average reading was used for those")
    return out


def _readings(p, n):
    """A prediction as n finite floats, or None."""
    if n == 1 and isinstance(p, (int, float)):
        p = [p]
    if not isinstance(p, list) or len(p) != n:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in p):
        return None
    return [float(v) for v in p]
