"""The workshop simulator. Pure standard library: it runs both on the host and
inside the sandbox next to an agent's program.

One machine. Jobs arrive over time; nobody knows what will arrive next. Each
job has a family, a duration, a due time and a weight (penalty per unit of
lateness). Switching the machine from family f to family g costs setup[f][g]
time units (0 within a family, 0 for the very first job). Whenever the machine
is free, the policy picks one of the waiting jobs, or chooses to wait for the
next arrival. Jobs cannot be interrupted.

Cost of an episode = total weight * lateness, divided by the number of jobs.
"""


def fifo(state):
    return min(state["waiting"], key=lambda j: j["arrival"])["id"]


def edd(state):
    return min(state["waiting"], key=lambda j: j["due"])["id"]


def run_episode(episode, choose, fallback=edd):
    """Simulate one episode. `choose(state)` returns a waiting job's id, or None
    to wait for the next arrival. A bad answer or an exception falls back to
    `fallback` for that decision and is counted.
    Returns (cost, order, errors, starts): starts[k] is when the k-th job began."""
    jobs = episode["jobs"]                       # sorted by arrival
    setup = episode["setup"]
    n = len(jobs)
    t, last, nxt = 0.0, None, 0
    waiting, order, starts, errors, total = {}, [], [], 0, 0.0
    while len(order) < n:
        while nxt < n and jobs[nxt]["arrival"] <= t:
            waiting[jobs[nxt]["id"]] = jobs[nxt]
            nxt += 1
        if not waiting:
            t = jobs[nxt]["arrival"]
            continue
        state = {"time": t, "last_family": last, "waiting": list(waiting.values()), "setup": setup,
                 "done": len(order), "more_coming": nxt < n}
        try:
            pick = choose(state)
        except Exception:                        # noqa: BLE001 - an agent's program may do anything
            pick, errors = "error", errors + 1
        if pick is None and nxt < n:
            t = jobs[nxt]["arrival"]             # wait for the next arrival, then decide again
            continue
        if pick not in waiting:
            if pick is not None and pick != "error":
                errors += 1
            pick = fallback(state)
        job = waiting.pop(pick)
        starts.append(t)
        t += (setup[last][job["family"]] if last is not None else 0) + job["duration"]
        if t > job["due"]:
            total += job["weight"] * (t - job["due"])
        last = job["family"]
        order.append(job["id"])
    return total / n, order, errors, starts


def order_cost(episode, order):
    """Cost of processing the jobs in a fixed order, each as early as possible. Used by the clairvoyant search."""
    jobs, setup = episode["jobs"], episode["setup"]
    t, last, total = 0.0, None, 0.0
    for i in order:
        job = jobs[i]
        if job["arrival"] > t:
            t = job["arrival"]
        t += (setup[last][job["family"]] if last is not None else 0) + job["duration"]
        if t > job["due"]:
            total += job["weight"] * (t - job["due"])
        last = job["family"]
    return total / len(jobs)


def schedule_cost(episode, order, starts):
    """Cost of a schedule as the harness reports it: the jobs in `order`, each
    begun at its time in `starts`, so time spent waiting is charged. Returns None
    if it is not a schedule the shop could have run: a job missing or repeated,
    or one begun before it arrived or before the machine was free."""
    jobs, setup = episode["jobs"], episode["setup"]
    if not (isinstance(order, list) and isinstance(starts, list) and len(order) == len(starts)
            and sorted(order) == list(range(len(jobs)))):
        return None
    t, last, total = 0.0, None, 0.0
    for i, start in zip(order, starts):
        job = jobs[i]
        if not isinstance(start, (int, float)) or start < job["arrival"] or start < t:
            return None
        t = start + ((setup[last][job["family"]] if last is not None else 0) + job["duration"])
        if t > job["due"]:
            total += job["weight"] * (t - job["due"])
        last = job["family"]
    return total / len(jobs)
