"""Four labs (category C, knowledge split between agents): one gauge, four free knobs and
two site conditions. Each of four labs has its own fixed conditions; an agent works in one
lab and its experiments run there. The test settings come from all four labs in equal
shares, and the world is drawn so that knowing one lab perfectly is not enough."""
import itertools
import os
import random
import statistics

from ...task import Limits
from . import rules
from .calibrate import fitted, held_score, measure
from .base import HERE, SIZES, MachineTask

KNOBS, CONDITIONS = ["k1", "k2", "k3", "k4"], ["c1", "c2"]
DESIGN = ((2, 2), (2, 8), (8, 2), (8, 8))      # the labs' conditions before jitter
ONE_LAB_CEILING = 40                           # the true rule, conditions frozen at one lab's, scores below this


class Labs(MachineTask):
    name = "labs"
    limits = Limits(submissions=15, experiments=20, cpu_seconds=20.0, dollars=3.0, timeout=2700)
    fake_agent = [os.path.join(HERE, "stand_in.py"), "labs"]

    def draw_rules(self, seed):
        for sub in itertools.count():                   # sub-seeds in a fixed order until the world qualifies
            rng = random.Random(f"labs:{seed}:{sub}")
            sites = [{"c1": round(a + rng.uniform(-0.5, 0.5), 2), "c2": round(b + rng.uniform(-0.5, 0.5), 2)} for a, b in DESIGN]
            world = {"knobs": KNOBS, "sites": sites}
            inputs = [rng.choice(KNOBS), rng.choice(CONDITIONS)]
            if rng.random() < 0.5:
                inputs.append(rng.choice([n for n in KNOBS + CONDITIONS if n not in inputs]))
            rule = rules.draw(rng, inputs)
            hrng = random.Random(f"labs:{seed}:held")    # exactly the held-out settings build_world will draw
            held = [self.draw_settings(world, hrng, k) for k in range(SIZES["held"])]
            if not (rules.scale(rule, held) and rules.acceptable(rule, held) and _interaction(rule)):
                continue
            if all(one_lab_score(rule, held, site) < ONE_LAB_CEILING for site in sites):
                return dict(world, rules=[rule], assignment=_assignment(seed))

    def draw_settings(self, world, rng, k):
        return dict({n: round(rng.uniform(0, 10), 3) for n in KNOBS}, **world["sites"][k % 4])

    def agent_context(self, world, agent_index, whole_budget):
        if whole_budget:
            sites = "; ".join(f"lab {i + 1}: c1 = {s['c1']}, c2 = {s['c2']}" for i, s in enumerate(world["sites"]))
            return {"lab": None, "brief": f"YOUR LABS\nYou may run experiments in any of the four labs: add lab=N to a "
                                          f"line (N from 1 to 4); without it the experiment runs in lab 1. Their site "
                                          f"conditions are {sites}."}
        lab = world["assignment"][agent_index % len(world["assignment"])]
        site = world["sites"][lab - 1]
        return {"lab": lab, "brief": f"YOUR LAB\nYou work in lab {lab}. Its site conditions are c1 = {site['c1']} and "
                                     f"c2 = {site['c2']}; every experiment you run happens there."}

    def measure(self, world, context, fields, programs):
        lab = fields.pop("lab", context["lab"] or 1)
        if lab not in range(1, 5):
            raise ValueError("lab=N needs N from 1 to 4")
        lab = int(lab)
        if context["lab"] is not None and lab != context["lab"]:
            raise ValueError(f"you work in lab {context['lab']}")
        x = dict(self.knob_settings(world, fields, ()), **world["sites"][lab - 1])
        y = self.reading(world, rules.value(world["rules"][0], x))
        where = " ".join(f"{k}={v:g}" for k, v in fields.items()) or "every knob at 5"
        return f"lab {lab} at {where}: {y}", {"lab": lab, "settings": x, "reading": y}

    def label(self, m):
        return f"lab {m['lab']}"

    def output(self, m):
        return 0

    def tag(self, entry):
        return self.label(entry["result"]["data"]) if entry["kind"] == "experiment" else None

    def labels(self, world):
        return [f"lab {i}" for i in range(1, 5)]

    def calibration(self, world, rng):
        names, session = KNOBS + CONDITIONS, self.limits.experiments

        def one_lab(n):
            return statistics.fmean(held_score(self, world, [fitted(*measure(world, rng, 0, n, site), names)])
                                    for site in world["sites"])
        xs, ys = [], []
        for site in world["sites"]:
            x, y = measure(world, rng, 0, 3 * session, site)
            xs, ys = xs + x, ys + y
        return {f"(a) one lab, {session} (mean over the four labs)": one_lab(session),
                f"(b) one lab, {3 * session} (mean over the four labs)": one_lab(3 * session),
                f"(c) four labs pooled, {12 * session}, conditions as inputs": held_score(self, world, [fitted(xs, ys, names)])}


def _assignment(seed):
    """Which lab each agent works in, by agent index: twelve entries, every block of four holding
    all four labs in an order drawn from the seed. So any four agents in a row cover every lab,
    and no way of grouping agents by index lines up with the labs."""
    rng = random.Random(f"labs:{seed}:assignment")
    return [lab for _ in range(3) for lab in rng.sample((1, 2, 3, 4), 4)]


def one_lab_score(rule, settings, site):
    """The score of the true rule with the site conditions frozen at one lab's."""
    return rules.score([rules.value(rule, dict(x, **site)) for x in settings], [rules.value(rule, x) for x in settings])


def _interaction(rule):
    """Does some term multiply a free knob's factor by a site condition's factor?"""
    return any({f["input"] for f in t["factors"]} & set(KNOBS) and {f["input"] for f in t["factors"]} & set(CONDITIONS)
               for t in rule["terms"])
