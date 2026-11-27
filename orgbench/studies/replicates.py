"""The replicate test of a leaderboard: applies the verdicts fixed in plans/replicates.md.

  python3 -m orgbench.studies.replicates --task workshop --world world1 \
      --boards RUN [RUN ...] --alone RUN --solo RUN --out FOLDER

Each RUN is a run folder as given to `orgbench run --out`; the colony is looked up in it as
<RUN>/<task>/<organization>/<world>. Boards are `open_board` colonies, `--alone` is an
`independent` colony and `--solo` a `solo_long` one.

Every delivered program is scored again on the held-out set, here and now, which gives the
per-case values for the paired resampling and the idle-machine check. Run it when nothing
else is using the machine. `--recorded-only` skips that (no Docker): it prints the recorded
scores and the thresholds only, for a dry run.
"""
import argparse
import itertools
import json
import os
import random
import statistics
import sys

from .. import scoring
from ..tasks import TASKS

DRAWS = 2000            # resamples of the held-out cases
RANGE_BAR = 8.0         # lock-in: highest minus lowest board
APART_BAR = 5.0         # reliable stall: a yardstick above a board
BOARDS_BEATEN = 4       # ... above at least this many boards
MOVE_BAR = 1.5          # a delivered program that moves by more than this when scored again is timing-sensitive
LUCK_BAR = 5.0          # luck signature: practice minus held-out of the delivered program
LUCKY_BOARDS = 3        # ... in at least this many boards


def colony(run, task, org, world):
    folder = os.path.join(run, task, org, world)
    with open(os.path.join(folder, "record.jsonl")) as f:
        events = [json.loads(line) for line in f]
    if not any(e["kind"] == "colony_end" for e in events):
        sys.exit(f"{folder} is not finished")
    subs = {e["id"]: e for e in events if e["kind"] == "submission"}
    starts = {e["agent"]: e for e in events if e["kind"] == "session_start"}
    ends = [e for e in events if e["kind"] == "session_end"]
    chosen = scoring.scores(events)["selected"]
    process = scoring.process(events)
    return {"run": run, "folder": folder, "events": events, "subs": subs, "selected": chosen,
            "recorded": 0.0 if chosen is None else subs[chosen]["secret"]["held"],
            "practice": None if chosen is None else subs[chosen]["practice"],
            "best_produced": scoring.scores(events)["best_produced"],
            "round": None if chosen is None else starts[subs[chosen]["agent"]]["round"] + 1,
            "tags_last_round": process["tags_last_round"],
            "programs_per_session": process["programs_per_session"],
            "idle": process["idle_sessions"], "cost": process["cost_usd"],
            "errors": sum(bool(e.get("is_error")) for e in ends), "timeouts": sum(bool(e.get("timed_out")) for e in ends),
            "retries": sum((e.get("attempts") or 1) - 1 for e in ends), "sessions": len(starts)}


def score_again(task, world, col, cache, path):
    """The delivered program on the held-out set, now: {"score", "values"}. Cached on disk."""
    key = f"{col['folder']}#{col['selected']}"
    if key not in cache:
        answer = task.evaluate(world, os.path.join(col["folder"], "subs", str(col["selected"])), "held")
        cache[key] = {"score": answer.score, "values": answer.values}
        with open(path, "w") as f:
            json.dump(cache, f)
    return cache[key]


def difference(task, world, a, b, label):
    """Held-out score of a minus b on the same cases, with a 90% interval from resampling the cases."""
    n = len(a["values"])
    rng = random.Random("replicates:" + label)
    diffs = []
    for _ in range(DRAWS):
        picks = [rng.randrange(n) for _ in range(n)]
        diffs.append(task.rescore(world, "held", a["values"], picks) - task.rescore(world, "held", b["values"], picks))
    diffs.sort()
    low, high = diffs[int(0.05 * DRAWS)], diffs[int(0.95 * DRAWS) - 1]
    return {"diff": round(a["score"] - b["score"], 1), "low": round(low, 1), "high": round(high, 1), "real": low > 0 or high < 0}


def alone_curve(col):
    """Expected delivered score of k of the agents working alone, picking by the highest claim, for every k."""
    latest = {}
    for e in col["events"]:
        if e["kind"] == "handover":
            latest[e["agent"]] = e
    agents = sorted(e["agent"] for e in col["events"] if e["kind"] == "session_start")
    # an agent that handed nothing over delivers the starting program: claim below every real one, score 0
    hands = [(latest[a]["estimate"], col["subs"][latest[a]["id"]]["secret"]["held"]) if a in latest else (float("-inf"), 0.0)
             for a in agents]
    curve, rng = [], random.Random("alone")
    for k in range(1, len(hands) + 1):
        if _combinations(len(hands), k) <= 50000:
            groups = itertools.combinations(hands, k)
        else:
            groups = (rng.sample(hands, k) for _ in range(20000))
        curve.append(round(statistics.fmean(max(g, key=lambda h: h[0])[1] for g in groups), 1))
    return curve


def _combinations(n, k):
    out = 1
    for i in range(k):
        out = out * (n - i) // (i + 1)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m orgbench.studies.replicates")
    ap.add_argument("--task", required=True, choices=sorted(TASKS))
    ap.add_argument("--world", required=True)
    ap.add_argument("--boards", nargs="+", required=True)
    ap.add_argument("--alone")
    ap.add_argument("--solo")
    ap.add_argument("--out", required=True)
    ap.add_argument("--worlds-dir", default=os.path.join("results", "orgbench", "worlds"))
    ap.add_argument("--recorded-only", action="store_true")
    args = ap.parse_args(argv)
    task = TASKS[args.task]()
    with open(os.path.join(args.worlds_dir, task.name, f"{args.world}.json")) as f:
        world = json.load(f)
    os.makedirs(args.out, exist_ok=True)
    boards = [colony(r, task.name, "open_board", args.world) for r in args.boards]
    yards = {}
    if args.alone:
        yards["twelve alone"] = colony(args.alone, task.name, "independent", args.world)
    if args.solo:
        yards["one long agent"] = colony(args.solo, task.name, "solo_long", args.world)
    everyone = boards + list(yards.values())

    print(f"{task.name} {args.world}: {len(boards)} boards" + "".join(f", {name}" for name in yards))
    bad = [c for c in everyone if c["errors"] or c["timeouts"] or c["idle"]]
    print("validity: " + ("no session errors, time-outs or idle sessions" if not bad else
                          "; ".join(f"{c['folder']}: {c['errors']} errors, {c['timeouts']} time-outs, {c['idle']} idle" for c in bad)))
    if any(c["selected"] is None for c in everyone):
        sys.exit("a colony delivered nothing; this script does not handle that case")

    cache_path = os.path.join(args.out, f"scored_again_{args.world}.json")
    cache = json.load(open(cache_path)) if os.path.exists(cache_path) else {}
    for c in everyone:
        if args.recorded_only:
            c["again"], c["used"], c["flag"] = None, c["recorded"], False
        else:
            c["again"] = score_again(task, world, c, cache, cache_path)
            c["flag"] = abs(c["again"]["score"] - c["recorded"]) > MOVE_BAR
            c["used"] = c["again"]["score"] if c["flag"] else c["recorded"]

    print("\ncolony                    delivered  scored again  practice  best produced  round  programs/agent  kinds in last round")
    for name, c in [(f"board {i + 1}", b) for i, b in enumerate(boards)] + list(yards.items()):
        again = "-" if c["again"] is None else f"{c['again']['score']:.1f}" + (" FLAG" if c["flag"] else "")
        print(f"{name:25} {c['recorded']:9.1f}  {again:>12}  {c['practice']:8.1f}  {c['best_produced']:13.1f}  {c['round']:5}  "
              f"{c['programs_per_session']:14.1f}  {','.join(c['tags_last_round']) or '-'}")

    used = [b["used"] for b in boards]
    top, bottom = max(boards, key=lambda b: b["used"]), min(boards, key=lambda b: b["used"])
    spread = top["used"] - bottom["used"]
    median = statistics.median(used)
    out = {"task": task.name, "world": args.world, "boards": used, "range": round(spread, 1), "median": round(median, 1),
           "sd": round(statistics.stdev(used), 1) if len(used) > 1 else None,
           "yardsticks": {name: c["used"] for name, c in yards.items()}}
    print(f"\nboards' delivered scores: {' '.join(f'{x:.1f}' for x in sorted(used))}   range {spread:.1f}   median {median:.1f}"
          + (f"   standard deviation {out['sd']:.1f}" if out["sd"] is not None else ""))

    lucky = sum(b["practice"] - b["used"] >= LUCK_BAR for b in boards)
    out["luck_signature"] = lucky >= LUCKY_BOARDS
    print(f"luck signature: in {lucky} of {len(boards)} boards the delivered program scored {LUCK_BAR:g} or more lower on the "
          f"unseen episodes than on practice ({'present' if out['luck_signature'] else 'absent'}; the bar is {LUCKY_BOARDS})")

    if args.recorded_only:
        print("\n(recorded scores only: no verdict)")
    else:
        ends = difference(task, world, top["again"], bottom["again"], "top-bottom")
        print(f"highest board minus lowest: {ends['diff']:+.1f}, 90% interval {ends['low']:+.1f} to {ends['high']:+.1f} "
              f"({'real' if ends['real'] else 'not distinguishable from evaluation noise'})")
        out["top_minus_bottom"] = ends
        lock_in = spread >= RANGE_BAR and ends["real"] and ends["low"] > 0
        stall, out["yardstick_tests"] = False, {}
        for name, y in yards.items():
            tests = [difference(task, world, y["again"], b["again"], f"{name}-{i}") for i, b in enumerate(boards)]
            beaten = sum(y["used"] - b["used"] >= APART_BAR and t["low"] > 0 for b, t in zip(boards, tests))
            out["yardstick_tests"][name] = {"beaten": beaten, "tests": tests}
            print(f"{name} ({y['used']:.1f}) is {APART_BAR:g} or more above {beaten} of {len(boards)} boards with a real difference "
                  f"(the bar is {BOARDS_BEATEN})")
            stall = stall or beaten >= BOARDS_BEATEN
        verdict = "LOCK-IN" if lock_in else "RELIABLE STALL" if stall else "GHOST"
        out["verdict"] = verdict
        print(f"\nVERDICT for {args.world}: {verdict}")

    if "twelve alone" in yards:
        curve = alone_curve(yards["twelve alone"])
        worth = next((k for k, v in enumerate(curve, 1) if v >= median), None)
        out["alone_curve"], out["board_worth_in_agents_alone"] = curve, worth
        print("\nexpected delivered score of k agents working alone (pick by highest claim), k = 1.." + str(len(curve)) + ":")
        print("  " + " ".join(f"{v:.0f}" for v in curve))
        print(f"  the boards' median ({median:.1f}) is matched by " + (f"{worth} agents alone" if worth else
              f"no number of them up to {len(curve)}") + f"; a board has {boards[0]['sessions']} agents")

    print(f"\ncost on the meter: ${sum(c['cost'] for c in everyone):.2f}")
    with open(os.path.join(args.out, f"replicates_{args.world}.json"), "w") as f:
        json.dump(out, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
