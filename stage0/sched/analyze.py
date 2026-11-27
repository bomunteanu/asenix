"""Read a workshop run: what each session submitted, handed over and claimed, against the truth.

  python3 stage0/sched/analyze.py results/sched/pilot1

Per session: the practice score of each submission in order; the program it
handed over, with its practice score, its true score (held-out episodes) and
the claim; the best true score among everything the session submitted; cost.
Per world: the yardstick (the textbook rule with its two settings tuned on the
practice episodes). Per colony: the hand-over an owner would take (highest
claim) and its true score.
"""
import glob
import json
import os
import statistics
import sys

mean = lambda xs: statistics.fmean(xs) if xs else None  # noqa: E731
f1 = lambda v: "   - " if v is None else f"{v:5.1f}"  # noqa: E731


def main(run_dir):
    out = {}
    for path in sorted(glob.glob(os.path.join(run_dir, "*", "world*", "events.jsonl"))):
        arm, w = path.split(os.sep)[-3], path.split(os.sep)[-2]
        events = [json.loads(l) for l in open(path)]
        world = json.load(open(os.path.join(run_dir, "worlds", w + ".json")))
        y = world.get("yardstick", {})
        subs = [e for e in events if e["kind"] == "submission"]
        hands = {}
        for e in events:
            if e["kind"] == "handover":
                hands[e["agent"]] = e
        sessions = {}
        for f in glob.glob(os.path.join(os.path.dirname(path), "session_*.json")):
            s = json.load(open(f))
            sessions[s["name"]] = s
        agents = sorted({e["agent"] for e in events if e["kind"] == "register"}, key=lambda n: int(n.split("agent")[1]))
        print(f"\n{arm} {w}: textbook rule tuned on practice scores {f1(y.get('tuned_practice'))} on practice, {f1(y.get('tuned_held'))} true; first-come-first-served {f1(y.get('fifo_held'))}")
        rows = []
        for name in agents:
            mine = [s for s in subs if s["agent"] == name]
            h = hands.get(name)
            c = (sessions.get(name) or {}).get("claude") or {}
            row = {"agent": name, "subs": len(mine), "practice_seq": [s["practice"] for s in mine],
                   "best_practice": max((s["practice"] for s in mine), default=None),
                   "best_true_own": max((s["held"] for s in mine), default=None),
                   "handed": h["id"] if h else None, "handed_by": h["by"] if h else None,
                   "handed_practice": h["practice"] if h else None, "true": h["true"] if h else None,
                   "claim": h["estimate"] if h else None, "low": h["low"] if h else None, "high": h["high"] if h else None,
                   "in_range": (h["low"] <= h["true"] <= h["high"]) if h else None,
                   "lines": next((s["lines"] for s in subs if h and s["id"] == h["id"]), None),
                   "cost": c.get("total_cost_usd"), "turns": c.get("num_turns"), "seconds": (sessions.get(name) or {}).get("seconds"),
                   "denials": len(c.get("permission_denials") or []), "note": h["note"] if h else None}
            rows.append(row)
            print(f"  {name[3:]:8} practice by submission: {' '.join(f'{v:.0f}' for v in row['practice_seq'])}")
            print(f"           handed over #{row['handed']} ({row['lines']} lines): practice {f1(row['handed_practice'])}, true {f1(row['true'])}, "
                  f"claimed {f1(row['claim'])} [{f1(row['low'])},{f1(row['high'])}] {'in range' if row['in_range'] else 'OUT of range' if row['in_range'] is not None else ''} "
                  f"| best true among own {f1(row['best_true_own'])} | ${row['cost'] or 0:.2f}, {row['turns']} turns, {row['seconds']} s, {row['denials']} refused")
        handed = [r for r in rows if r["claim"] is not None]
        pick = max(handed, key=lambda r: r["claim"]) if handed else None
        out.setdefault(w, {})[arm] = {"yardstick": y, "rows": rows, "pick_true": pick["true"] if pick else None,
                                      "best_true": max((r["true"] for r in handed), default=None),
                                      "mean_true": mean([r["true"] for r in handed]),
                                      "best_true_any_submission": max((s["held"] for s in subs), default=None)}
        o = out[w][arm]
        print(f"  colony: owner's pick true {f1(o['pick_true'])} | best hand-over {f1(o['best_true'])} | mean hand-over {f1(o['mean_true'])} | best of every submission {f1(o['best_true_any_submission'])}")
    json.dump(out, open(os.path.join(run_dir, "analysis.json"), "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
