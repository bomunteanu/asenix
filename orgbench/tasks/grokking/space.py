"""The settings of a training run: what can be set, within which bounds, and how a random setting is drawn.
Standard library only (the trainer is the one file that needs PyTorch).

The bounds are where a first pilot of random runs found grokking to happen at all (results/orgbench/runs/
grokking/pilot): with learning rates from 0.0003 to 0.03, weight decay from 0.03 to 10, fractions from 0.2 and
the plain Adam optimizer as a choice, 3 of 20 random runs grokked within 10,000 steps and none with Adam."""
import math

CHOICES = {"operation": ("add", "subtract", "multiply", "divide"),
           "batch_size": (128, 256, 512)}
RANGES = {"fraction": (0.25, 0.6, "even"),            # (lowest, highest, how a random value is spread between them)
          "learning_rate": (1e-3, 2e-2, "by ratio"),
          "weight_decay": (0.3, 3.0, "by ratio"),
          "init_scale": (0.5, 2.0, "by ratio")}
NAMES = ("operation", "fraction", "learning_rate", "weight_decay", "init_scale", "batch_size")


def tidy(x):
    """A number to three significant digits, so that a setting reads the same wherever it is printed."""
    return float(f"{x:.3g}")


def draw(rng):
    """A random setting: each choice equally likely, each number spread evenly or evenly by ratio over its range."""
    s = {}
    for name in NAMES:
        if name in CHOICES:
            s[name] = rng.choice(CHOICES[name])
        else:
            low, high, how = RANGES[name]
            s[name] = tidy(rng.uniform(low, high) if how == "even" else math.exp(rng.uniform(math.log(low), math.log(high))))
    return s


def check(fields):
    """A complete setting from name -> text or value. Raises ValueError naming what is wrong."""
    unknown = sorted(set(fields) - set(NAMES))
    missing = [n for n in NAMES if n not in fields]
    if unknown:
        raise ValueError(f"unknown name(s): {', '.join(unknown)}; the names are {', '.join(NAMES)}")
    if missing:
        raise ValueError(f"missing: {', '.join(missing)}; a run needs all of {', '.join(NAMES)}")
    s = {}
    for name in NAMES:
        v = fields[name]
        if name in CHOICES:
            options = CHOICES[name]
            if isinstance(options[0], int):
                try:
                    v = int(float(v)) if float(v) == int(float(v)) else v
                except (TypeError, ValueError, OverflowError):      # not a number, or an infinite one: refused below
                    pass
            if v not in options:
                raise ValueError(f"{name} must be one of {', '.join(map(str, options))}")
            s[name] = v
        else:
            low, high, _ = RANGES[name]
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{name} must be a number")
            if not low <= v <= high:                       # also refuses nan
                raise ValueError(f"{name} must be between {low:g} and {high:g}")
            s[name] = tidy(v)
    return s


def line(s):
    """A setting as one line of name=value words, in the fixed order."""
    return " ".join(f"{n}={s[n]:g}" if isinstance(s[n], float) else f"{n}={s[n]}" for n in NAMES)
