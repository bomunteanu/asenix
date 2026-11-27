"""The open board in relays: twelve agents in three rounds of four, with the open board's schedule, text and
visibility. In every round the first two agents start as on the open board; the last two are told to wait for
the result of the first two and then go on from it, and only they get the `wait` command, which holds until a
program better than the best one there was when their session started appears on the board. Four sessions
still run side by side, as on the open board, but only two start work at once, as on open_board_pairs."""
from dataclasses import replace

from .open_board import OpenBoard

SECOND = """YOUR JOB: two other researchers who started at the same moment as you are working on the next step now, so do not start on it yourself. First run `python3 lab.py wait`: it returns when a program better than the best one there was when you started appears on the board, or after 90 seconds (then run it again). When it reports a better program, fetch that program and work on what comes after it. Do not use your experiments or your submissions before that. If three waits in a row report nothing, start from the best program on the board yourself."""


class Relay(OpenBoard):
    name = "relay"

    def assign(self, specs, history):
        first = len(specs) - len(specs) // 2
        return [replace(s, role="first") if k < first else replace(s, role="second", brief=SECOND)
                for k, s in enumerate(specs)]

    def waits(self, spec):
        return spec.role == "second"
