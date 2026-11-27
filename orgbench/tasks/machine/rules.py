"""The hidden rules of a machine, and the score of a prediction.

A rule maps a few inputs (knobs, site conditions, the output of an earlier
stage) to a gauge's reading. It is a sum of 1 to 3 terms; each term is a
coefficient times a product of 1 or 2 factors; each factor is one of six shapes
of one input, with a random parameter. Each term is divided by its own spread
so that no shape drowns the others, and the whole rule is then scaled so that,
over the settings a task tests on, it has mean 50 and standard deviation 10.
A rule is plain data (JSON), so it can live in a world file.
"""
import math
import statistics

SHAPES = {                       # name -> range of its parameter a
    "linear": (0.0, 10.0),       # x - a
    "square": (0.0, 10.0),       # (x - a)^2
    "root": (0.1, 3.0),          # sqrt(x + a)
    "saturating": (0.5, 5.0),    # x / (x + a)
    "decaying": (1.0, 5.0),      # exp(-x / a)
    "threshold": (2.0, 6.0),     # max(0, x - a)
}
MIN_SHARE = 0.10                 # every input of a rule explains at least this share of its variance


def shape(name, x, a):
    if name == "linear":
        return x - a
    if name == "square":
        return (x - a) ** 2
    if name == "root":
        return math.sqrt(max(0.0, x + a))
    if name == "saturating":
        return x / (x + a)
    if name == "decaying":
        return math.exp(-x / a)
    return max(0.0, x - a)


def draw(rng, inputs):
    """A random rule over the named inputs (2 or 3 of them), every one used. Not yet scaled: see `scale`."""
    n_terms = rng.randint((len(inputs) + 1) // 2, 3)
    order = rng.sample(inputs, len(inputs))
    terms = [[order[k]] if k < len(order) else [rng.choice(inputs)] for k in range(n_terms)]
    for k, name in enumerate(order[n_terms:]):              # inputs left over become second factors
        terms[k].append(name)
    for t in terms:
        if len(t) == 1 and rng.random() < 0.5:
            t.append(rng.choice([n for n in inputs if n != t[0]]))
    return {"terms": [{"coef": rng.choice((-1, 1)) * rng.uniform(0.5, 2.0),
                       "factors": [_factor(rng, name) for name in t]} for t in terms]}


def _factor(rng, name):
    kind = rng.choice(sorted(SHAPES))
    return {"input": name, "shape": kind, "a": round(rng.uniform(*SHAPES[kind]), 3)}


def _term(term, x):
    p = term["coef"]
    for f in term["factors"]:
        p *= shape(f["shape"], x[f["input"]], f["a"])
    return p


def scale(rule, sample):
    """Fix each term's divisor and the rule's gain and offset on `sample` (a list of input dicts).
    Returns False if a term does not vary at all, so the rule cannot be scaled."""
    for t in rule["terms"]:
        sd = statistics.pstdev(_term(t, x) for x in sample)
        if sd < 1e-9:
            return False
        t["norm"] = sd
    raw = [_raw(rule, x) for x in sample]
    sd = statistics.pstdev(raw)
    if sd < 1e-9:
        return False
    rule["gain"] = 10.0 / sd
    rule["offset"] = 50.0 - rule["gain"] * statistics.fmean(raw)
    return True


def _raw(rule, x):
    return sum(_term(t, x) / t["norm"] for t in rule["terms"])


def value(rule, x):
    """The rule's noise-free reading for the inputs in x."""
    return rule["offset"] + rule["gain"] * _raw(rule, x)


def inputs_of(rule):
    return sorted({f["input"] for t in rule["terms"] for f in t["factors"]})


def score(predicted, truth):
    """100 * (1 - mean squared error / variance of the truth), floor -100."""
    mean = statistics.fmean(truth)
    var = statistics.fmean((y - mean) ** 2 for y in truth)
    mse = statistics.fmean((p - y) ** 2 for p, y in zip(predicted, truth))
    return max(-100.0, 100.0 * (1.0 - mse / var)) if var > 0 else -100.0


def acceptable(rule, sample, frozen=5.0):
    """A scaled rule fit for a world: its readings are not concentrated on a spike (the middle
    80% span at least 1.5 standard deviations) and every input matters (holding it at `frozen`
    leaves at most 90 of the score)."""
    truth = sorted(value(rule, x) for x in sample)
    if truth[int(0.9 * len(truth))] - truth[int(0.1 * len(truth))] < 15.0:
        return False
    return all(held_score(rule, sample, name, frozen) <= 100 * (1 - MIN_SHARE) for name in inputs_of(rule))


def held_score(rule, sample, name, at):
    """The score a predictor gets that knows the rule but holds input `name` at `at`."""
    return score([value(rule, dict(x, **{name: at})) for x in sample], [value(rule, x) for x in sample])
