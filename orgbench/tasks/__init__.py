"""The tasks. To add one: make a folder here with a Task subclass and add one line below
(the machine folder holds three tasks that share a generator)."""
from .grokking import Grokking
from .machine import Gauges, Staircase
from .points import Points
from .predict import Predict
from .sequences import Sequences
from .workshop import Workshop

# Retired: machine.Labs ("Four labs"). It failed its admission test on 2026-11-25 (trivial once
# the labs' data sit in one pool; see plans/references.md). The module and its tests remain.
TASKS = {
    "workshop": Workshop,
    "gauges": Gauges,
    "staircase": Staircase,
    "points": Points,
    "sequences": Sequences,
    "predict": Predict,
    "grokking": Grokking,
}
