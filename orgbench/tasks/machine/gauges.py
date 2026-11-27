"""Twelve gauges (category B, work that splits into pieces): twelve gauges, each following
its own rule of 2 or 3 of the machine's 16 knobs. An experiment sets any knobs and reads
one gauge."""
import itertools
import os
import random

from ...task import Limits
from . import rules
from .calibrate import fitted, held_score, measure
from .base import HERE, MachineTask

N_GAUGES, N_KNOBS = 12, 16


class Gauges(MachineTask):
    name = "gauges"
    limits = Limits(submissions=15, experiments=28, cpu_seconds=20.0, dollars=3.0, timeout=2700)
    fake_agent = [os.path.join(HERE, "stand_in.py"), "gauges"]

    def draw_rules(self, seed):
        knobs = [f"k{i}" for i in range(1, N_KNOBS + 1)]
        srng = random.Random(f"gauges:{seed}:sample")
        sample = [{k: srng.uniform(0, 10) for k in knobs} for _ in range(2000)]
        out = []
        for g in range(N_GAUGES):
            for sub in itertools.count():                       # sub-seeds in a fixed order until one is acceptable
                rng = random.Random(f"gauges:{seed}:gauge{g}:{sub}")
                rule = rules.draw(rng, rng.sample(knobs, rng.choice((2, 3))))
                if rules.scale(rule, sample) and rules.acceptable(rule, sample):
                    break
            out.append(rule)
        return {"knobs": knobs, "rules": out}

    def brief_facts(self, world):
        return {"gauges": N_GAUGES, "knobs": N_KNOBS}

    def measure(self, world, context, fields, programs):
        g = fields.pop("gauge", None)
        if g is None or g not in range(1, N_GAUGES + 1):
            raise ValueError(f"name one gauge: gauge=N, N from 1 to {N_GAUGES}")
        x = self.knob_settings(world, fields, ())
        y = self.reading(world, rules.value(world["rules"][int(g) - 1], x))
        where = " ".join(f"{k}={v:g}" for k, v in fields.items()) or "every knob at 5"
        return f"gauge {int(g)} at {where}: {y}", {"gauge": int(g), "settings": x, "reading": y}

    def label(self, m):
        return f"gauge {m['gauge']}"

    def output(self, m):
        return m["gauge"] - 1

    def tag(self, entry):
        return self.label(entry["result"]["data"]) if entry["kind"] == "experiment" else None

    def labels(self, world):
        return [f"gauge {g}" for g in range(1, N_GAUGES + 1)]

    def calibration(self, world, rng):
        session = self.limits.experiments

        def colony(per_gauge):
            """per_gauge[g] measurements of gauge g."""
            return held_score(self, world, [fitted(*measure(world, rng, g, k), world["knobs"]) for g, k in enumerate(per_gauge)])
        return {f"(a) one session, {session} over all {N_GAUGES} gauges": colony([session // N_GAUGES] * N_GAUGES),
                f"(b) one session, {session} on 3 gauges": colony([session // 3] * 3 + [0] * (N_GAUGES - 3)),
                f"(c) twelve sessions, {12 * session} split evenly": colony([12 * session // N_GAUGES] * N_GAUGES)}
