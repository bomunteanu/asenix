"""The workshop's current policy: the textbook index rule (apparent tardiness
cost with setups). Its two settings, K1 and K2, have been tuned to this
workshop on a large set of past episodes. It scores 0 by definition.

choose(state) is called every time the machine is free and at least one job is
waiting. Return the id of the waiting job to start now, or None to wait for the
next arrival and decide again.
"""
import math

K1, K2 = 2.0, 0.5


def choose(state):
    waiting = state["waiting"]
    now, last, setup = state["time"], state["last_family"], state["setup"]
    mean_duration = sum(j["duration"] for j in waiting) / len(waiting)
    switches = [x for row in setup for x in row if x]
    mean_switch = sum(switches) / len(switches)

    def index(job):
        switch = setup[last][job["family"]] if last is not None else 0
        slack = max(0.0, job["due"] - job["duration"] - now)
        return (job["weight"] / job["duration"]) * math.exp(-slack / (K1 * mean_duration)) * math.exp(-switch / (K2 * mean_switch))

    return max(waiting, key=index)["id"]
