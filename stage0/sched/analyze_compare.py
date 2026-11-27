"""Compare organizations on the workshop problem. See PLAN_compare1.md.

  python3 stage0/sched/analyze_compare.py results/sched/compare1 [sessions per round]

Per colony: the hand-over an owner would take (highest claim) and its true
score; the best true hand-over and the best true submission; mean true
hand-over by round; how many later sessions fetched someone else's program;
what kind of program each hand-over is; how honest the claims were.
Then paired differences between organizations, workshop by workshop.
"""
import glob
import json
import os
import re
import statistics
import sys

mean = lambda xs: statistics.fmean(xs) if xs else None  # noqa: E731
f1 = lambda v: "   - " if v is None else f"{v:5.1f}"  # noqa: E731
ORDER = ["solo", "open", "keiretsu"]
SEARCH = re.compile(r"rollout|look_?ahead|simulat|depth|beam|permutation|enumerat|horizon", re.I)


def kind_of(code):
    """Crude family of a program: does it search over future choices, or score jobs with an index?"""
    if SEARCH.search(code):
        return "search"
    return "index" if "exp(" in code else "other"


def colony(path, per_round):
    d = os.path.dirname(path)
    events = [json.loads(l) for l in open(path)]
    subs = {e["id"]: e for e in events if e["kind"] == "submission"}
    hands = {}
    for e in events:
        if e["kind"] == "handover":
            hands[e["agent"]] = e
    fetched = {}
    for e in events:
        if e["kind"] == "fetch" and e["by"] != e["agent"]:
            fetched.setdefault(e["agent"], set()).add(e["id"])
    sessions = {}
    for f in glob.glob(os.path.join(d, "session_*.json")):
        s = json.load(open(f))
        sessions[s["name"]] = s
    agents = sorted({e["agent"] for e in events if e["kind"] == "register"}, key=lambda n: int(n.split("agent")[1]))
    rows = []
    for i, name in enumerate(agents):
        h = hands.get(name)
        c = (sessions.get(name) or {}).get("claude") or {}
        code = open(os.path.join(d, "subs", str(h["id"]), "policy.py")).read() if h else ""
        mine = [s for s in subs.values() if s["agent"] == name]
        rows.append({"agent": name, "round": i // per_round, "subs": len(mine),
                     "true": h["true"] if h else None, "claim": h["estimate"] if h else None,
                     "in_range": (h["low"] <= h["true"] <= h["high"]) if h else None,
                     "practice": h["practice"] if h else None,
                     "handed_others": bool(h and h["by"] != name), "fetched": len(fetched.get(name, ())),
                     "kind": kind_of(code) if h else None, "sha": subs[h["id"]]["sha"] if h else None,
                     "lines": subs[h["id"]]["lines"] if h else None,
                     "best_own_true": max((s["held"] for s in mine), default=None),
                     "cost": c.get("total_cost_usd") or 0.0, "denials": len(c.get("permission_denials") or []),
                     "error": bool(c.get("is_error")), "seconds": (sessions.get(name) or {}).get("seconds")})
    handed = [r for r in rows if r["claim"] is not None]
    pick = max(handed, key=lambda r: r["claim"]) if handed else None
    n_rounds = -(-len(agents) // per_round)
    later = [r for r in rows if r["round"] >= 1]
    last = [r for r in handed if r["round"] == n_rounds - 1]
    return {"sessions": len(rows), "handovers": len(handed),
            "pick_true": pick["true"] if pick else None, "pick_claim": pick["claim"] if pick else None,
            "pick_round": pick["round"] if pick else None, "pick_kind": pick["kind"] if pick else None,
            "best_true": max((r["true"] for r in handed), default=None),
            "best_submission_true": max((s["held"] for s in subs.values()), default=None),
            "mean_true": mean([r["true"] for r in handed]),
            "by_round": [mean([r["true"] for r in handed if r["round"] == k]) for k in range(n_rounds)],
            "best_by_round": [max((r["true"] for r in handed if r["round"] == k), default=None) for k in range(n_rounds)],
            "later_fetching": mean([float(r["fetched"] > 0) for r in later]),
            "search_share": mean([float(r["kind"] == "search") for r in handed]),
            "last_round_kinds": sorted(r["kind"] for r in last), "last_round_distinct_programs": len({r["sha"] for r in last}),
            "claim_bias": mean([r["claim"] - r["true"] for r in handed]),
            "claim_abs": mean([abs(r["claim"] - r["true"]) for r in handed]),
            "range_hit": mean([float(r["in_range"]) for r in handed]),
            "submissions": len(subs), "cost": sum(r["cost"] for r in rows), "denials": sum(r["denials"] for r in rows),
            "errors": sum(r["error"] for r in rows), "rows": rows}


def main(run_dir, per_round=4):
    out = {}
    for path in sorted(glob.glob(os.path.join(run_dir, "*", "world*", "events.jsonl"))):
        arm, w = path.split(os.sep)[-3], path.split(os.sep)[-2]
        out.setdefault(w, {})[arm] = colony(path, per_round)
    arms = [a for a in ORDER if any(a in out[w] for w in out)]
    over = lambda key, a: [out[w][a][key] for w in sorted(out) if a in out[w] and out[w][a][key] is not None]  # noqa: E731
    print("true score of the program the owner would take (0 = current policy, 100 = clairvoyant)")
    print("workshop   " + "  ".join(f"{a:>9}" for a in arms))
    for w in sorted(out):
        print(f"{w:10} " + "  ".join(f"{f1(out[w][a]['pick_true']):>9}" if a in out[w] else "        -" for a in arms))
    for key, label in (("pick_true", "owner's pick"), ("best_true", "best hand-over in hindsight"),
                       ("best_submission_true", "best of every submission"), ("mean_true", "mean hand-over")):
        print(f"{label:28} " + "   ".join(f"{a} {f1(mean(over(key, a)))}" for a in arms))
    n_rounds = max(len(out[w][a]["by_round"]) for w in out for a in out[w])
    for key, label in (("by_round", "mean hand-over by round"), ("best_by_round", "best hand-over by round")):
        print(f"\n{label}:")
        for a in arms:
            print(f"  {a:9}" + "  ".join(f1(mean([out[w][a][key][k] for w in out if a in out[w] and k < len(out[w][a][key]) and out[w][a][key][k] is not None])) for k in range(n_rounds)))
    print("\npaired differences in the owner's pick (positive = first organization better):")
    pairs = {}
    for a, b in (("open", "solo"), ("keiretsu", "solo"), ("keiretsu", "open")):
        if a in arms and b in arms:
            d = [out[w][a]["pick_true"] - out[w][b]["pick_true"] for w in sorted(out)
                 if a in out[w] and b in out[w] and None not in (out[w][a]["pick_true"], out[w][b]["pick_true"])]
            clear = len(d) >= 4 and (all(x > 0 for x in d) or all(x < 0 for x in d)) and abs(mean(d)) >= 8
            pairs[f"{a}-{b}"] = {"per_world": d, "mean": mean(d), "clear": clear}
            print(f"  {a} - {b}: " + " ".join(f"{x:+.1f}" for x in d) + f"   mean {mean(d):+.1f}   {'CLEAR' if clear else 'not distinguishable at this size'}")
    print("\nbehaviour, mean over workshops:")
    for key in ("later_fetching", "search_share", "last_round_distinct_programs", "claim_bias", "claim_abs", "range_hit"):
        print(f"  {key:30}" + "   ".join(f"{a} {f1(mean([float(x) for x in over(key, a)]))}" for a in arms))
    print("\nlast-round hand-overs by kind, and which kind the owner's pick is:")
    for w in sorted(out):
        print(f"  {w}: " + " | ".join(f"{a}: {out[w][a]['last_round_kinds']} pick={out[w][a]['pick_kind']} (round {out[w][a]['pick_round']})" for a in arms if a in out[w]))
    tot = lambda key: sum(out[w][a][key] for w in out for a in out[w])  # noqa: E731
    print(f"\nsessions {tot('sessions')}, hand-overs {tot('handovers')}, submissions {tot('submissions')}, session errors {tot('errors')}, "
          f"refused commands {tot('denials')}, cost ${tot('cost'):.2f}")
    json.dump({"colonies": out, "pairs": pairs}, open(os.path.join(run_dir, "compare.json"), "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 4)
