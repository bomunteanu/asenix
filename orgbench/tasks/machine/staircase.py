"""Staircase (category D, a long chain): six stages with two knobs each. Stage 1's gauge
depends on its knobs; every later stage's gauge depends on its own two knobs and on what
the stage before actually puts out. A stage can be studied only by an agent holding a
program that already predicts the stage before well: a practice score of 80 or more on
it, which means predicting held-back measurements of that stage from at least 8 of them."""
import itertools
import os
import random

from ...task import Limits
from . import fit, rules
from .base import HERE, MachineTask

N_STAGES = 6
GATE = 80.0                       # practice score on stage s-1 that opens stage s to experiments
CHAIN_SHARE = (0.25, 0.60)        # the share of a stage that the previous stage's output explains lies in this range
PER_STAGE = 40                    # calibration: measurements per stage for the held-out scores


def stage_knobs(s):
    return [f"k{2 * s - 1}", f"k{2 * s}"]


def carried(y):
    """What a stage receives from the stage before: its reading, mapped onto the 0 to 10 scale of a knob."""
    return min(10.0, max(0.0, 5.0 + (y - 50.0) / 4.0))


class Staircase(MachineTask):
    name = "staircase"
    limits = Limits(submissions=15, experiments=20, cpu_seconds=20.0, dollars=3.0, timeout=2700)
    fake_agent = [os.path.join(HERE, "stand_in.py"), "staircase"]

    def draw_rules(self, seed):
        knobs = [k for s in range(1, N_STAGES + 1) for k in stage_knobs(s)]
        srng = random.Random(f"staircase:{seed}:sample")
        sample = [{k: srng.uniform(0, 10) for k in knobs} for _ in range(2000)]
        out, before = [], None
        for s in range(1, N_STAGES + 1):
            rows = sample if before is None else [dict(x, u=carried(y)) for x, y in zip(sample, before)]
            names = stage_knobs(s) + ([] if before is None else ["u"])
            for sub in itertools.count():                   # sub-seeds in a fixed order until one is acceptable
                rng = random.Random(f"staircase:{seed}:stage{s}:{sub}")
                rule = rules.draw(rng, names)
                if not (rules.scale(rule, rows) and rules.acceptable(rule, rows)):
                    continue
                if before is None or CHAIN_SHARE[0] <= 1 - rules.held_score(rule, rows, "u", 5.0) / 100 <= CHAIN_SHARE[1]:
                    break
            out.append(rule)
            before = [rules.value(rule, x) for x in rows]
        return {"knobs": knobs, "rules": out}

    def truth(self, world, settings):
        out = []
        for r in world["rules"]:
            out.append(rules.value(r, settings if not out else dict(settings, u=carried(out[-1]))))
        return out

    def brief_facts(self, world):
        return {"gate": round(GATE)}

    def measure(self, world, context, fields, programs):
        s = fields.pop("stage", None)
        if s is None or s not in range(1, N_STAGES + 1):
            raise ValueError(f"name one stage: stage=N, N from 1 to {N_STAGES}")
        s = int(s)
        if s > 1 and not any((p["log"]["labels"][s - 2] or 0) >= GATE for p in programs):
            raise ValueError(f"stage {s} is closed to you: none of the programs you submitted or fetched has a practice "
                             f"score of {GATE:g} or more on stage {s - 1}")
        x = self.knob_settings(world, fields, ())
        y = self.reading(world, self.truth(world, x)[s - 1])
        where = " ".join(f"{k}={v:g}" for k, v in fields.items()) or "every knob at 5"
        return f"stage {s} at {where}: {y}", {"stage": s, "settings": x, "reading": y}

    def label(self, m):
        return f"stage {m['stage']}"

    def output(self, m):
        return m["stage"] - 1

    def tag(self, entry):
        if entry["kind"] == "experiment":
            return self.label(entry["result"]["data"])
        passed = [s + 1 for s, v in enumerate(entry["log"]["labels"]) if (v or 0) >= GATE]
        return f"passes stage {max(passed)}" if passed else None

    def labels(self, world):
        return [f"stage {s}" for s in range(1, N_STAGES + 1)]

    def calibration(self, world, rng):
        """Every stage fitted with the same number n of measurements, each stage fed the previous fitted
        stage's prediction. For each stage: the smallest n (in steps of 5) at which it and every stage
        before it score at least the gate's 80 against the truth (on the verification settings). Then
        the held-out score with stages 1 to k fitted from PER_STAGE measurements each and the rest
        predicted at their averages."""
        out, needed = {}, [None] * N_STAGES
        for n in range(10, 101, 5):
            chain = self._fit_chain(world, rng, n)
            passing = True
            for s in range(N_STAGES):
                cases = world["sets"]["verify"]
                score = rules.score([chain(c["settings"], s + 1)[s] for c in cases], [c["truth"][s] for c in cases])
                passing = passing and score >= GATE
                if passing and needed[s] is None:
                    needed[s] = n
            if passing:
                break
        for s in range(N_STAGES):
            out[f"stage {s + 1}: measurements per stage to pass {GATE:g} (105 = over 100)"] = needed[s] or 105
        chain = self._fit_chain(world, rng, PER_STAGE)
        cases = world["sets"]["held"]
        for k in range(1, N_STAGES + 1):
            values = [chain(c["settings"], k) + world["start"][k:] for c in cases]
            out[f"stages 1 to {k} fitted, {PER_STAGE} measurements each"] = self.rescore(world, "held", values, range(len(cases)))
        return out

    def _fit_chain(self, world, rng, n):
        """Fit every stage from n fresh measurements. Returns chain(settings, k): predictions of stages 1 to k."""
        models = []

        def chain(x, k):
            y = []
            for s in range(k):
                y.append(fit.apply(models[s], x if s == 0 else dict(x, u=carried(y[-1]))))
            return y
        for s in range(N_STAGES):
            xs = [{k: rng.uniform(0, 10) for k in world["knobs"]} for _ in range(n)]
            ys = [self.truth(world, x)[s] + rng.gauss(0, world["noise"]) for x in xs]
            rows = [x if s == 0 else dict(x, u=carried(chain(x, s)[-1])) for x in xs]
            models.append(fit.fit(rows, ys, stage_knobs(s + 1) + (["u"] if s else [])))
        return chain
