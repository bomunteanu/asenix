"""Calibration of the machine tasks, free and without agents: scripted efforts with the
generic fitter (fit.py), scored on the held-out set of fresh worlds. Each task's scenarios
are its `calibration` method; this module runs them over seeds and prints the table.

    python3 -m orgbench calibrate gauges --seeds 10

Every measurement is a reading at uniformly random knob settings, with the world's noise.
With fewer than 10 measurements of a gauge the fitter keeps the average the starting
program gives. Targets: one session alone clearly below 40; a pooled, well-divided colony
above 75; a staircase stage passing 80 after roughly 20 to 30 measurements.
"""
import random
import statistics

from . import fit, rules


def run(task, seeds):
    """The calibration table for a machine task, as text."""
    worlds = [task.build_world(seed) for seed in range(1, seeds + 1)]
    rows = [task.calibration(w, random.Random(f"calibrate:{w['seed']}")) for w in worlds]
    out = [f"{task.name}: {seeds} worlds (seeds 1 to {seeds}), noise {worlds[0]['noise']}; held-out score unless stated",
           f"  {'scenario':58}{'mean':>7}{'min':>7}{'max':>7}"]
    for k in rows[0]:
        vals = [r[k] for r in rows]
        out.append(f"  {k:58}{statistics.fmean(vals):7.1f}{min(vals):7.1f}{max(vals):7.1f}")
    return "\n".join(out)


def measure(world, rng, gauge, n, extra=None):
    """n readings of one gauge at uniformly random knob settings: (settings, readings)."""
    xs = [dict({k: rng.uniform(0, 10) for k in world["knobs"]}, **(extra or {})) for _ in range(n)]
    return xs, [rules.value(world["rules"][gauge], x) + rng.gauss(0, world["noise"]) for x in xs]


def held_score(task, world, predictors):
    """Score on the held-out set when gauge g is predicted by predictors[g] (or its average if None)."""
    cases = world["sets"]["held"]
    values = [[p(c["settings"]) if p else world["start"][g] for g, p in enumerate(predictors)] for c in cases]
    return task.rescore(world, "held", values, range(len(cases)))


def fitted(xs, ys, names):
    """A fitted predictor, or None (keep the average the starting program gives) below 10 measurements."""
    if len(xs) < 10:
        return None
    model = fit.fit(xs, ys, names)
    return lambda x: fit.apply(model, x)
