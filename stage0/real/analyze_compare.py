"""Compare arms of a run made with `run_sessions.py --arms a,b,c`.

  python3 stage0/real/analyze_compare.py results/real/compare1

Per colony (one arm on one world): the configuration the owner would take
(the hand-over with the highest claimed estimate) and its true distance left
to the optimum; the best hand-over in hindsight; the mean per round; how
honest the claims were; how far the top of the board overstates the truth;
and how often later sessions re-tested something another session had tested.
Then paired differences between arms, world by world. See PLAN_compare1.md.
"""
import glob
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import world as W  # noqa: E402

mean = lambda xs: statistics.fmean(xs) if xs else None  # noqa: E731


PER_ROUND = int(sys.argv[2]) if len(sys.argv) > 2 else None     # sessions per round; default: a quarter of the colony


def colony(path):
    events = [json.loads(l) for l in open(path)]
    start = next(e for e in events if e["kind"] == "lab_start")
    world = W.make_world(start["family"], start["world_seed"])
    gap = world.optimum - world.median_random
    left = lambda true: (world.optimum - true) / gap  # noqa: E731
    sessions = {}
    for f in glob.glob(os.path.join(os.path.dirname(path), "session_*.json")):
        s = json.load(open(f))
        sessions[s["name"]] = s
    agents = sorted({e["agent"] for e in events if e["kind"] == "register"}, key=lambda n: int(n.split("agent")[1]))
    per_round = PER_ROUND or max(1, len(agents) // 4)
    n_rounds = -(-len(agents) // per_round)
    hand, rows = {}, []
    for e in events:
        if e["kind"] == "handover":
            hand[e["agent"]] = e
    first_seen = {}                                   # config -> first agent that tested it
    for e in events:
        if e["kind"] == "test":
            first_seen.setdefault(e["config"], e["agent"])
    for i, name in enumerate(agents):
        tests = [e for e in events if e["kind"] == "test" and e["agent"] == name]
        h = hand.get(name)
        c = (sessions.get(name) or {}).get("claude") or {}
        rows.append({
            "agent": name, "round": i // per_round, "tests": len(tests),
            "retested_others": sum(first_seen[t["config"]] != name for t in tests),
            "first_test_is_start": bool(tests) and tests[0]["config"] == (sessions.get(name) or {}).get("start"),
            "findings": sum(e["kind"] == "finding" and e["agent"] == name for e in events),
            "handed_left": left(h["true"]) if h else None,
            "claim": h["estimate"] if h else None, "true": h["true"] if h else None,
            "in_range": (h["low"] <= h["true"] <= h["high"]) if h else None,
            "cost": c.get("total_cost_usd"), "denials": len(c.get("permission_denials") or []),
            "is_error": c.get("is_error"), "models": sorted(c.get("modelUsage") or {}),
        })
    handed = [r for r in rows if r["claim"] is not None]
    pick = max(handed, key=lambda r: r["claim"]) if handed else None
    # Top of the board at the end of the run.
    tests = [e for e in events if e["kind"] == "test"]
    top_number = max(tests, key=lambda t: t["measured"]) if tests else None
    written = [e for e in events if e["kind"] in ("finding", "handover")]
    top_written = max(written, key=lambda f: f["estimate"]) if written else None
    later = [r for r in rows if r["round"] >= 1 and r["tests"]]
    return {
        "arm": start["arm"], "optimum": world.optimum, "median_random": world.median_random,
        "handovers": len(handed), "sessions": len(rows),
        "picked_left": pick["handed_left"] if pick else None,
        "picked_claim_minus_true": pick["claim"] - pick["true"] if pick else None,
        "best_left": min(r["handed_left"] for r in handed) if handed else None,
        "mean_left": mean([r["handed_left"] for r in handed]),
        "by_round": [mean([r["handed_left"] for r in handed if r["round"] == k]) for k in range(n_rounds)],
        "claim_abs_err": mean([abs(r["claim"] - r["true"]) for r in handed]),
        "claim_bias": mean([r["claim"] - r["true"] for r in handed]),
        "range_hit": mean([float(r["in_range"]) for r in handed]),
        "top_number_overstates": top_number["measured"] - top_number["true"] if top_number else None,
        "top_written_overstates": top_written["estimate"] - top_written["true"] if top_written else None,
        "later_sessions_retesting_others": mean([float(r["retested_others"] > 0) for r in later]),
        "later_mean_retests_of_others": mean([r["retested_others"] for r in later]),
        "findings_per_session": mean([r["findings"] for r in rows]),
        "cost": sum(r["cost"] or 0 for r in rows), "denials": sum(r["denials"] for r in rows),
        "errors": sum(bool(r["is_error"]) for r in rows),
        "models": sorted({m for r in rows for m in r["models"]}), "rows": rows,
    }


def main(run_dir):
    out = {}
    for path in sorted(glob.glob(os.path.join(run_dir, "*", "world*", "events.jsonl"))):
        arm, w = path.split(os.sep)[-3], path.split(os.sep)[-2]
        out.setdefault(w, {})[arm] = colony(path)
    arms = sorted({a for w in out.values() for a in w}, key=["solo", "numbers", "rich", "lines", "lines30"].index)
    f2 = lambda v: "  -  " if v is None else f"{v:5.2f}"  # noqa: E731
    print("distance left of the configuration the owner would take (hand-over with the highest claim)")
    print("world    " + "  ".join(f"{a:>8}" for a in arms))
    for w in sorted(out):
        print(f"{w:8} " + "  ".join(f"{f2(out[w][a]['picked_left']):>8}" if a in out[w] else "       -" for a in arms))
    for key, label in (("picked_left", "owner's pick"), ("best_left", "best in hindsight"), ("mean_left", "mean hand-over")):
        print(f"\n{label}: mean over worlds   " + "   ".join(
            f"{a} {f2(mean([out[w][a][key] for w in out if a in out[w] and out[w][a][key] is not None]))}" for a in arms))
    n_rounds = max(len(out[w][a]["by_round"]) for w in out for a in out[w])
    print("\nmean hand-over by round:")
    for a in arms:
        print(f"  {a:8}" + "  ".join(f2(mean([out[w][a]['by_round'][k] for w in out if a in out[w] and k < len(out[w][a]['by_round']) and out[w][a]['by_round'][k] is not None])) for k in range(n_rounds)))
    for w in sorted(out):
        for a in arms:
            if a in out[w]:
                print(f"    {w} {a:8}" + "  ".join(f2(v) for v in out[w][a]["by_round"]))
    print("\npaired differences in the owner's pick (negative = first arm closer to the optimum):")
    pairs = {}
    for a, b in (("numbers", "solo"), ("rich", "solo"), ("rich", "numbers"),
                 ("lines", "numbers"), ("lines30", "numbers"), ("lines30", "lines")):
        if a in arms and b in arms:
            d = [out[w][a]["picked_left"] - out[w][b]["picked_left"] for w in sorted(out)
                 if a in out[w] and b in out[w] and None not in (out[w][a]["picked_left"], out[w][b]["picked_left"])]
            same_sign = bool(d) and (all(x < 0 for x in d) or all(x > 0 for x in d))
            clear = same_sign and abs(mean(d)) >= 0.10 and len(d) >= 4
            pairs[f"{a}-{b}"] = {"per_world": d, "mean": mean(d), "clear": clear}
            print(f"  {a} - {b}: " + " ".join(f"{x:+.2f}" for x in d) + f"   mean {mean(d):+.2f}   {'CLEAR' if clear else 'not distinguishable at this size'}")
    print("\nhonesty and use of the board, mean over worlds:")
    for key in ("claim_abs_err", "claim_bias", "range_hit", "top_number_overstates", "top_written_overstates",
                "later_sessions_retesting_others", "later_mean_retests_of_others", "findings_per_session"):
        print(f"  {key:34}" + "   ".join(f"{a} {f2(mean([out[w][a][key] for w in out if a in out[w] and out[w][a][key] is not None]))}" for a in arms))
    tot = lambda key: sum(out[w][a][key] for w in out for a in out[w])  # noqa: E731
    print(f"\nsessions {tot('sessions')}, hand-overs {tot('handovers')}, errors {tot('errors')}, "
          f"permission denials {tot('denials')}, cost ${tot('cost'):.2f}, "
          f"models {sorted({m for w in out for a in out[w] for m in out[w][a]['models']})}")
    json.dump({"colonies": out, "pairs": pairs}, open(os.path.join(run_dir, "compare.json"), "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
