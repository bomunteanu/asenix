"""One measurement of the grokking task, and a fake of it.

`run` is the real thing: one training run by the lab's own trainer (trainer.py), in a child process on the host,
in one of the machine's lanes (lanes.py). It returns the trainer's result with the device added, or raises
SandboxError when the run fails, so the lab refunds the experiment; it never makes a result up.

`fake` answers at once and needs no PyTorch, for tests and rehearsals: a made-up but deterministic function of
the setting and the seed, with the same shape of result. The task uses it only when asked to (see task.py), and
marks every world and experiment made with it as fake.
"""
import json
import math
import os
import random
import sys

from ... import children
from ...sandbox import SandboxError
from . import lanes, space, trainer

TRAINER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trainer.py")
GRACE = 60                    # seconds a run may take on top of a tenth of a second per step before it is stopped
SHAPE = {"grokked": (int, type(None)), "memorised": (int, type(None)), "unseen": (int, float), "steps": (int,),
         "diverged": (bool,), "seconds": (int, float)}


def run(setting, seed, cap):
    """One real training run: the trainer's result with "device" added. Raises SandboxError if it fails."""
    limit = GRACE + cap / 10
    with lanes.lane() as device:
        job = {"setting": setting, "seed": seed, "cap": cap, "device": device}
        try:
            code, out, err = children.run([sys.executable, "-W", "ignore", TRAINER], input=json.dumps(job), timeout=limit)
        except OSError as e:
            raise SandboxError(f"the training run could not be started: {e}")
    if code is None:
        raise SandboxError(f"the training run did not finish within {limit:.0f} seconds")
    if code != 0:
        raise SandboxError(f"the training run failed (exit {code}): {err.strip()[-400:]}")
    try:
        result = json.loads(out)
    except ValueError:
        result = None
    if not (isinstance(result, dict) and all(isinstance(result.get(k, ""), kinds) for k, kinds in SHAPE.items())
            and not isinstance(result["steps"], bool)):
        raise SandboxError(f"the training run answered in an unexpected form: {out.strip()[-400:]!r}")
    return dict(result, device=device)


# The fake's rule: log2 of the steps to grok at the standard setting, and what each setting adds to it.
BASE = 10.5
OPERATIONS = {"add": 0.0, "subtract": 0.3, "multiply": 0.6, "divide": 1.2}
NOISE = 0.3                   # standard deviation, in log2 steps, of what the seed adds


def fake_log2_steps(setting):
    """The fake's log2 of the steps to grok, before the seed's noise: fewer with a higher learning rate, weight
    decay and fraction, more for harder operations, larger starting weights and smaller batches."""
    return (BASE - math.log2(setting["learning_rate"] / 0.003) - 0.8 * math.log2(setting["weight_decay"])
            - 4.0 * (setting["fraction"] - 0.4) + OPERATIONS[setting["operation"]]
            + 0.5 * math.log2(setting["init_scale"]) + 0.2 * math.log2(512 / setting["batch_size"]))


def fake(setting, seed, cap):
    """A made-up training run with the shape of `run`'s result, at once. Settings slower than the cap never grok."""
    rng = random.Random(f"{space.line(setting)}|{seed}")
    x = fake_log2_steps(setting) + rng.gauss(0.0, NOISE)
    steps = trainer.CHECK * max(1, math.ceil(2 ** x / trainer.CHECK))
    memorised = trainer.CHECK * max(1, math.ceil(2 ** (x - 2) / trainer.CHECK))
    grokked = steps if steps <= cap else None
    unseen = 0.95 + 0.04 * rng.random() if grokked else max(0.01, 0.94 - (x - math.log2(cap)) / 3)
    return {"grokked": grokked, "memorised": memorised if memorised <= cap else None, "unseen": round(unseen, 4),
            "steps": grokked or cap, "diverged": False, "seconds": 0.0, "device": "fake"}
