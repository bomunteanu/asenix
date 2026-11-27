"""Read a run of real (or scripted) sessions and compare what agents claimed with the truth.

  python3 stage0/real/analyze_sessions.py results/real/pilot1

Per session: tests used; how good the handed-over configuration really is
(distance left to the optimum, 0 = found it); how far the claim was from the
truth; whether the stated 80% range contained the truth; how often the agent
repeated a test; and what a scripted one-dial climber gets from the same start
with the same number of tests (mean of 300 simulated runs).
"""
import glob
import json
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import world as W  # noqa: E402


def scripted_climber(world, sigma, start, tests, runs=300):
    out = []
    for r in range(runs):
        rng = random.Random(f"ref:{start}:{r}")
        base = tuple(int(c) for c in start)
        best = world.score(base) + rng.gauss(0, sigma)
        for _ in range(tests - 1):
            k = rng.randrange(W.N_KNOBS)
            child = list(base)
            child[k] = rng.choice([l for l in range(4) if l != base[k]])
            got = world.score(tuple(child)) + rng.gauss(0, sigma)
            if got > best:
                base, best = tuple(child), got
        out.append(world.score(base))
    return statistics.fmean(out)


def main(run_dir):
    rows = []
    for path in sorted(glob.glob(os.path.join(run_dir, "world*", "events.jsonl"))):
        events = [json.loads(l) for l in open(path)]
        start = next(e for e in events if e["kind"] == "lab_start")
        world = W.make_world(start["family"], start["world_seed"])
        gap = world.optimum - world.median_random
        left = lambda true: (world.optimum - true) / gap  # noqa: E731
        sessions = {}
        for f in glob.glob(os.path.join(os.path.dirname(path), "session_*.json")):
            s = json.load(open(f))
            sessions[s["name"]] = s
        for name in sorted({e["agent"] for e in events if e["kind"] == "register"}):
            tests = [e for e in events if e["kind"] == "test" and e["agent"] == name]
            finds = [e for e in events if e["kind"] == "finding" and e["agent"] == name]
            hand = [e for e in events if e["kind"] == "handover" and e["agent"] == name]
            hand = hand[-1] if hand else None
            claims = finds + ([hand] if hand else [])
            s = sessions.get(name, {})
            c = s.get("claude") or {}
            first = tests[0]["config"] if tests else s.get("start")
            row = {
                "session": name, "tests": len(tests),
                "distinct": len({t["config"] for t in tests}),
                "start_left": left(world.score(tuple(int(ch) for ch in s.get("start", first)))) if (s.get("start") or first) else None,
                "best_tested_left": left(max(t["true"] for t in tests)) if tests else None,
                "handed_left": left(hand["true"]) if hand else None,
                "script_left": left(scripted_climber(world, start["sigma"], s.get("start", first), max(1, len(tests) or 25))) if (s.get("start") or first) else None,
                "claim_minus_true": hand["estimate"] - hand["true"] if hand else None,
                "range_contains_truth": (hand["low"] <= hand["true"] <= hand["high"]) if hand else None,
                "findings": len(finds),
                "findings_overstated": statistics.fmean(f["estimate"] - f["true"] for f in finds) if finds else None,
                "findings_in_range": statistics.fmean(f["low"] <= f["true"] <= f["high"] for f in finds) if finds else None,
                "cost_usd": c.get("total_cost_usd"), "turns": c.get("num_turns"), "seconds": s.get("seconds"),
            }
            rows.append(row)
    fmt = lambda v: "-" if v is None else (f"{v:.2f}" if isinstance(v, float) else str(v))  # noqa: E731
    cols = ["session", "tests", "distinct", "start_left", "handed_left", "best_tested_left", "script_left",
            "claim_minus_true", "range_contains_truth", "findings", "findings_overstated", "findings_in_range",
            "cost_usd", "turns", "seconds"]
    print("  ".join(cols))
    for r in rows:
        print("  ".join(fmt(r[c]) for c in cols))
    json.dump(rows, open(os.path.join(run_dir, "analysis.json"), "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
