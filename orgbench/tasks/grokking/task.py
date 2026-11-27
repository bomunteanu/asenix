"""Grokking: whether and when a small network suddenly gets the unseen part of its table right.

A hidden machine that is real. A one-layer transformer learns `a op b mod 97` from a fraction of all pairs
(trainer.py). An experiment is one real training run under settings the agent chooses, made by the lab on the
host (measure.py), never by agent code. The agent hands over predict(settings) = [chance, steps]: the probability
that a run under those settings groks within the cap, and how many steps it takes when it does. It is judged on
HELD random settings nobody has run, each trained TRUTH_RUNS times when the world was built, on two questions,
each scored 100 * (1 - mean squared error / variance of the truth), floor -100 (rules.score):
- whether: the chance against the share of the setting's runs that grokked (a diverged run did not), every setting;
- when: log2 of the steps against the mean log2 grokking step of its runs that grokked, where at least one did.
The score is the mean of the two. Harness and cross-validation are the machine tasks' (machine/base.py).

The measurement is real unless the task is made with another one, or with none while the environment sets
ORGBENCH_GROKKING_FAKE=1, which uses measure.fake (for tests and rehearsals). A world and every experiment made
that way say "fake": true, and `python3 -m orgbench run` refuses to start real agents on them.

The map of settings can be divided into parts, one per agent (parts.py). An agent holding a part runs only inside
it, and what its experiment lines do not name stays at its part's home setting instead of the standard setting.
"""
import json
import math
import os
import random
from concurrent.futures import ThreadPoolExecutor, as_completed

from ...task import Evaluation, Limits
from ..machine import rules
from ..machine.base import MIN_SCORED, MachineTask
from . import lanes, measure, parts, space, trainer

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = 5000                    # steps: a run stops there, and one that has not grokked by then did not grok
HELD = 300                    # settings in the truth
TRUTH_RUNS = 2                # training runs of each truth setting
DEFAULTS = {"operation": "add", "fraction": 0.4, "learning_rate": 0.003, "weight_decay": 1.0, "init_scale": 1.0,
            "batch_size": 512}                    # the standard setting: what an experiment line does not name
FAKE = "ORGBENCH_GROKKING_FAKE"                   # set to 1 to use the fake measurement, for tests and rehearsals
EXAMPLES = ("learning_rate=0.01", "operation=divide weight_decay=2 batch_size=128")     # experiment lines in the brief
MEANINGS = {"operation": "Which of the four tables the network learns.",                 # each setting, in the brief
            "fraction": "The share of all pairs the network trains on; the rest are unseen.",
            "learning_rate": "How large a step the optimizer (AdamW) takes.",
            "weight_decay": "How strongly every step pulls the weights towards zero.",
            "init_scale": "Every weight matrix and embedding starts out multiplied by this.",
            "batch_size": "How many training pairs each step uses, drawn at random from the training pairs."}


class Grokking(MachineTask):
    name = "grokking"
    subject = "network"
    owner = "institute"
    cases = "settings"
    program_file = "predictor.py"
    entry = "predict"
    limits = Limits(submissions=15, experiments=8, cpu_seconds=20.0, dollars=3.0, timeout=5400)
    experiments_at_once = 8
    slow_world = True
    fake_agent = os.path.join(HERE, "stand_in.py")

    def __init__(self, train=None):
        """`train(setting, seed, cap)` makes one training run: measure.run, the real one, unless another is given,
        or unless none is given and the environment sets ORGBENCH_GROKKING_FAKE=1 (then measure.fake).
        Every measurement but the real one is fake."""
        switch = os.environ.get(FAKE, "")
        if switch not in ("", "1"):
            raise ValueError(f"{FAKE} must be 1 or unset, not {switch!r}")
        self.train = train or (measure.fake if switch == "1" else measure.run)
        self.fake = self.train is not measure.run

    def build_world(self, seed, cache=None, log=None):
        """Draws HELD settings and trains each TRUTH_RUNS times, side by side in every lane. `cache`: a folder that
        keeps every finished run, so that an interrupted build resumes; `log` is told the progress every 20 runs."""
        rng = random.Random(f"grokking:{seed}:held")
        settings = [space.draw(rng) for _ in range(HELD)]
        jobs = [(k, r) for k in range(HELD) for r in range(TRUTH_RUNS)]
        if cache:
            os.makedirs(cache, exist_ok=True)

        def one(job):
            k, r = job
            spec = {"setting": settings[k], "seed": random.Random(f"grokking:{seed}:{k}:{r}").randrange(2 ** 31),
                    "cap": CAP, "fake": self.fake}
            path = cache and os.path.join(cache, f"{k}-{r}.json")
            if path and os.path.exists(path):
                with open(path) as f:
                    kept = json.load(f)
                if kept["job"] == spec:                 # a run kept under other settings, cap or measurement is redone
                    return kept["result"]
            result = self.train(spec["setting"], spec["seed"], CAP)
            if path:
                with open(path + ".tmp", "w") as f:
                    json.dump({"job": spec, "result": result}, f)
                os.replace(path + ".tmp", path)
            return result

        results = {}
        pool = ThreadPoolExecutor(len(lanes.names()))
        try:
            futures = {pool.submit(one, job): job for job in jobs}
            for done, future in enumerate(as_completed(futures), 1):
                results[futures[future]] = future.result()
                if log and done % 20 == 0:
                    log(f"{done} of {len(jobs)} training runs done")
        finally:
            pool.shutdown(cancel_futures=True)      # runs under way finish and are kept; no other starts
        cases = []
        for k, s in enumerate(settings):
            runs = [results[(k, r)] for r in range(TRUTH_RUNS)]
            cases.append({"id": k, "settings": s, "truth": truth(runs), "runs": runs})
        timed = [c["truth"][1] for c in cases if c["truth"][1] is not None]
        if not timed:
            raise ValueError(f"no run of world {seed} grokked within {CAP} steps: the question 'when' has no truth")
        return {"task": self.name, "seed": seed, "fake": self.fake, "cap": CAP, "knobs": list(space.NAMES),
                "start": [round(sum(c["truth"][0] for c in cases) / len(cases), 3), round(sum(timed) / len(timed), 3)],
                "sets": {"held": cases}}

    def experiment(self, world, context, request, programs):
        fields = {}
        for word in request:
            name, sep, value = word.partition("=")
            if not sep:
                raise ValueError(f"'{word}' is not of the form name=value")
            if name in fields:
                raise ValueError(f"{name} is given twice")
            fields[name] = value
        mine = context.get("part")                       # the agent's part, when the map is divided
        setting = space.check(dict(DEFAULTS if mine is None else context["division"][mine]["home"], **fields))
        if mine is not None:
            other = parts.part_of(context["division"], setting)
            if other != mine:
                raise ValueError(f"{space.line(setting)} lies in part {other + 1} of the map, not in yours (part {mine + 1}): "
                                 "its number settings are nearer to that part's home than to yours. Nothing was run.")
        seed = random.SystemRandom().randrange(2 ** 31)
        result = self.train(setting, seed, world["cap"])
        at = grokked_at(result)
        return {"text": f"{space.line(setting)}: {describe(result, world['cap'])}",
                "data": {"settings": setting, "steps": at or world["cap"], "grokked": at is not None,
                         "memorised": result["memorised"], "unseen": result["unseen"]},
                "seed": seed, "device": result["device"], "seconds": result["seconds"], "fake": self.fake}

    def scored(self, world, p):
        """[chance, steps] as it is scored: the chance put within 0 to 1; log2 of the steps, put within CHECK to the cap."""
        return [min(1.0, max(0.0, p[0])), math.log2(min(world["cap"], max(trainer.CHECK, p[1])))]

    def gauge_scores(self, world, which, values, picks):
        """[whether, when] on the cases at `picks`; "when" only over cases where a run grokked (-100 if there are none,
        as rules.score gives when the truth does not vary)."""
        cases = world["sets"][which]
        timed = [i for i in picks if cases[i]["truth"][1] is not None]
        return [rules.score([values[i][0] for i in picks], [cases[i]["truth"][0] for i in picks]),
                rules.score([values[i][1] for i in timed], [cases[i]["truth"][1] for i in timed]) if timed else -100.0]

    def practice(self, world, submission_dir):
        """The two questions on the measurements stored with the program, each predicted by a load that did not see
        it (`cross_check`): whether over all of them, when over those that grokked. A question is not scored, and
        counts as 0, with fewer than MIN_SCORED of its measurements or when they all came out the same (rules.score
        would then give -100 whatever the program says: eight runs that all grokked say nothing about "whether")."""
        data, predicted, after, log = self.cross_check(world, submission_dir)
        grokked = [m for m in data if m["grokked"]]
        asked = (("whether", "runs", data, [float(m["grokked"]) for m in data], 0),
                 ("when", "runs that grokked", grokked, [math.log2(m["steps"]) for m in grokked], 1))
        scores, parts = [], []
        for question, what, runs, outcomes, k in asked:
            if len(runs) < MIN_SCORED:
                scores.append(None)
                parts.append(f"{question}: no score, {len(runs)} {what}")
            elif len(set(outcomes)) == 1:
                scores.append(None)
                parts.append(f"{question}: no score, the {len(runs)} {what} all came out the same")
            else:
                scores.append(round(rules.score([predicted[m["n"]][k] for m in runs], outcomes), 1))
                parts.append(f"{question}: {scores[-1]:.1f} from {len(runs)} {what}")
        lines = [f"(checked on the {len(data)} measurements you hold, each hidden once: 0 = answering the same for every "
                 "run, 100 = predicting the hidden runs exactly)", "; ".join(parts)]
        return Evaluation(round(sum(s or 0.0 for s in scores) / 2, 1), "\n".join(lines + after),
                          [predicted[m["n"]] for m in sorted(data, key=lambda m: m["n"])],
                          {"labels": scores, "counts": [len(data), len(grokked)], **log})

    def label(self, m):
        return "runs"

    def output(self, m):
        return 0

    def tag(self, entry):
        return "runs" if entry["kind"] == "experiment" else None

    def labels(self, world):
        return ["runs"]

    def starting_files(self, world):
        with open(os.path.join(HERE, "starting_predictor.py")) as f:
            code = f.read()
        share, when = world["start"]
        return {"predictor.py": code.replace("ANSWER = []", f"ANSWER = [{share}, {round(2 ** when, 1)}]")}

    def division(self, world, n, seed):
        return parts.division(n, seed, self.limits.experiments)

    def brief(self, world):
        return self.brief_for(world, {})

    def brief_for(self, world, context):
        """The brief; for an agent holding a part of the map, its experiments start from the part's home setting
        and its example lines lie in the part. A result still shows the standard setting: it only shows the form."""
        held, cap = world["sets"]["held"], world["cap"]
        sample = {"grokked": 1250, "memorised": 400, "unseen": 0.9612, "steps": 1250, "diverged": False}
        entry = {"settings": DEFAULTS, "steps": 1250, "grokked": True, "memorised": 400, "unseen": 0.9612, "by": "a4", "n": 17}
        standard = space.line(space.check(DEFAULTS))
        part = context["division"][context["part"]] if "part" in context else None
        with open(os.path.join(HERE, "brief.md")) as f:
            return f.read().format(
                p=trainer.P, top=trainer.P - 1, width=trainer.WIDTH, check=trainer.CHECK, cap=cap,
                memorised=f"{trainer.MEMORISED:.0%}", grokked=f"{trainer.GROKKED:.0%}", count=len(space.NAMES),
                settings="\n".join(f"  - {n}: {_values(n)}. {MEANINGS[n]}" for n in space.NAMES),
                example=json.dumps(DEFAULTS), cpu=round(self.limits.cpu_seconds), entry=json.dumps(entry),
                base="your home setting" if part else "the standard setting",
                base_line=space.line(part["home"]) if part else standard,
                examples="\n".join("    " + e for e in (part["examples"] if part else EXAMPLES)), at_once=self.experiments_at_once,
                grokked_line=f"{standard}: {describe(sample, cap)}",
                not_grokked_line=f"{standard}: {describe(dict(sample, grokked=None, unseen=0.31, steps=cap), cap)}",
                held=len(held), truth_runs=len(held[0]["runs"]), spread=_spread(), least=MIN_SCORED)

    def calibrate(self, seeds):
        """The machine tasks' scripted calibration builds worlds, and here a world is hours of training: none."""
        return f"{self.name} has no calibration: its worlds are real training runs (see the pilot instead)"


def grokked_at(result):
    """The step at which a run grokked, or None if it did not (a run that diverged did not)."""
    return None if result["diverged"] else result["grokked"]


def truth(runs):
    """[share of the runs that grokked, mean log2 grokking step of those that did, or None if none did]."""
    steps = [grokked_at(r) for r in runs if grokked_at(r) is not None]
    return [round(len(steps) / len(runs), 4), round(sum(math.log2(s) for s in steps) / len(steps), 4) if steps else None]


def describe(result, cap):
    """What a run shows, as the agent reads it after the run's settings."""
    if result["diverged"]:
        what = f"the training diverged by step {result['steps']} and did not grok"
    elif result["grokked"] is None:
        what = f"did not grok within {cap} steps (unseen accuracy at the end {result['unseen']:.2f})"
    else:
        what = f"grokked at step {result['grokked']}"
    if result["memorised"] is not None:
        return f"{what}; memorised the training pairs by step {result['memorised']}"
    if result["grokked"] is not None and not result["diverged"]:        # it stopped at grokking: "never" would mislead
        return f"{what}; it had not yet memorised the training pairs ({trainer.MEMORISED:.0%} of them right) when it did"
    return f"{what}; never memorised the training pairs"


def _values(name):
    """The values a setting may take, in words, as space.py has them."""
    if name in space.CHOICES:
        options = [str(v) for v in space.CHOICES[name]]
        return ", ".join(options[:-1]) + " or " + options[-1]
    low, high, _ = space.RANGES[name]
    return f"any number from {low:g} to {high:g}"


def _spread():
    """How the truth's settings are drawn, in words, as space.py draws them."""
    even = [n for n in space.NAMES if n in space.RANGES and space.RANGES[n][2] == "even"]
    ratio = [n for n in space.NAMES if n in space.RANGES and space.RANGES[n][2] == "by ratio"]
    low, high, _ = space.RANGES[ratio[0]]
    return (f"each choice equally likely, {_and(even)} spread evenly over its range, and {_and(ratio)} spread evenly "
            f"by ratio, so that {ratio[0]} is as likely to be between {low:g} and {2 * low:g} as between "
            f"{high / 2:g} and {high:g}")


def _and(words):
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
