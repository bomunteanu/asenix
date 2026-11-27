"""The scores of a colony, what it did, and the reading rule (SPEC section 6).

Two scores per colony, both on the held-out set no agent ever saw:
- delivered: the program the organization's own selection hands to the owner. The main
  score. If it selects nothing, the owner keeps the starting point, which scores 0.
- best produced: the best program anywhere in the colony's record (0 if there is none).

Reading rule: organizations are compared on identical worlds, as paired differences.
A difference counts when its 90% interval, from resampling worlds, excludes zero, and
only when every task in the comparison has at least MIN_WORLDS worlds: with fewer, the
interval is shown but no verdict is given. Over several tasks the headline is the
average of the tasks' mean differences.
"""
import random
import statistics

MIN_WORLDS = 6


def scores(events):
    """Both scores of one colony, from its full record (secret part included)."""
    subs = {e["id"]: e for e in events if e["kind"] == "submission"}
    chosen = next((e["id"] for e in events if e["kind"] == "selection"), None)
    return {"selected": chosen,
            "delivered": 0.0 if chosen is None else subs[chosen]["secret"]["held"],
            "best_produced": max((s["secret"]["held"] for s in subs.values()), default=0.0)}


def process(events):
    """What the colony did, to read beside its scores."""
    subs = {e["id"]: e for e in events if e["kind"] == "submission"}
    starts = {e["agent"]: e for e in events if e["kind"] == "session_start"}
    author = {}                                     # program -> who submitted it first
    for s in subs.values():
        author.setdefault(s["sha"], s["agent"])
    latest = {}
    for e in events:
        if e["kind"] == "handover":
            latest[e["agent"]] = e
    hands = list(latest.values())
    last_round = max((e["round"] for e in starts.values()), default=0)
    last = [subs[h["id"]] for h in hands if starts[h["agent"]]["round"] == last_round]
    error = [h["estimate"] - subs[h["id"]]["secret"]["held"] for h in hands]
    active = {e["agent"] for e in events if e["kind"] in ("submission", "experiment", "handover", "fetch", "verified")}
    return {"sessions": len(starts), "submissions": len(subs),
            "idle_sessions": sum(a not in active for a in starts),      # never used the lab at all: a launch or brief failure
            "programs_per_session": len(subs) / len(starts) if starts else None,
            "unchanged_share": _mean([float(author[subs[h["id"]]["sha"]] != h["agent"]) for h in hands]),
            "distinct_last_round": len({s["sha"] for s in last}),
            "tags_last_round": sorted({s["tag"] for s in last if s.get("tag")}),
            "claim_error": _mean([abs(x) for x in error]), "claim_bias": _mean(error),
            "fetched_others": sum(e["kind"] == "fetch" and e["by"] != e["agent"] for e in events),
            "cost_usd": sum(e.get("cost_usd") or 0.0 for e in events if e["kind"] == "session_end")}


def paired(a, b):
    """World-by-world differences a - b, for two {world: score} maps, over the worlds both have."""
    worlds = sorted(set(a) & set(b))
    return worlds, [a[w] - b[w] for w in worlds]


def interval(diffs_by_task, draws=10000, seed=0):
    """90% interval of the average over tasks of the mean difference, resampling worlds within
    each task. None when a task has fewer than two worlds: there is nothing to resample."""
    if not diffs_by_task or any(len(d) < 2 for d in diffs_by_task):
        return None
    rng = random.Random(seed)
    means = sorted(statistics.fmean(statistics.fmean(rng.choices(d, k=len(d))) for d in diffs_by_task)
                   for _ in range(draws))
    return means[draws * 5 // 100], means[draws * 95 // 100 - 1]


def verdict(diffs_by_task):
    """(90% interval or None, verdict) for differences listed by task, under the reading rule."""
    iv = interval(diffs_by_task)
    if iv is None:
        return None, "needs 2 or more worlds"
    if any(len(d) < MIN_WORLDS for d in diffs_by_task):
        return iv, "too few worlds"
    return iv, "counts" if iv[0] > 0 or iv[1] < 0 else "does not count"


def counts(diffs_by_task):
    """Does this difference count under the reading rule? Never with fewer than MIN_WORLDS worlds in a task."""
    return verdict(diffs_by_task)[1] == "counts"


def _mean(xs):
    return statistics.fmean(xs) if xs else None
