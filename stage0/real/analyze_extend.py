"""Behaviour in a run made with --continue-from: who built on the leader, and what scouts did.

  python3 stage0/real/analyze_extend.py results/real/extend1 [first_new_session]

For every session added by the extension: the leading configuration at the
moment it started (best single measurement on record), how many dials its
hand-over is from that leader, whether it counts as "on the leader" (within 8
dials), and for scouts whether they complied and what they reached. Also the
stall check for the plain arm: mean hand-over in round 4 against round 8.
"""
import glob
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import world as W  # noqa: E402

ham = lambda a, b: sum(x != y for x, y in zip(a, b))  # noqa: E731
mean = lambda xs: statistics.fmean(xs) if xs else float("nan")  # noqa: E731


def main(run_dir, first_new=8):
    table = {}
    for path in sorted(glob.glob(os.path.join(run_dir, "*", "world*", "events.jsonl"))):
        arm, w = path.split(os.sep)[-3], path.split(os.sep)[-2]
        events = [json.loads(l) for l in open(path)]
        st = events[0]
        world = W.make_world(st["family"], st["world_seed"])
        gap = world.optimum - world.median_random
        left = lambda t: (world.optimum - t) / gap  # noqa: E731
        sessions = {}
        for f in glob.glob(os.path.join(os.path.dirname(path), "session_*.json")):
            s = json.load(open(f))
            sessions[s["name"]] = s
        tests = [e for e in events if e["kind"] == "test"]
        hands = {e["agent"]: e for e in events if e["kind"] == "handover"}
        rows = []
        for name, s in sessions.items():
            idx = int(name.split("agent")[1])
            mine = [t for t in tests if t["agent"] == name]
            if idx < first_new or not mine:
                continue
            before = [t for t in tests if t["t"] < mine[0]["t"] and t["agent"] != name]
            leader = max(before, key=lambda t: t["measured"])
            h = hands.get(name)
            first_base = min(ham(mine[0]["config"], leader["config"]), 99)
            rows.append({
                "agent": idx, "diverted": bool(s.get("diverted")),
                "leader_true_left": left(leader["true"]),
                "dials_from_leader": ham(h["config"], leader["config"]) if h else None,
                "dials_from_own_start": ham(h["config"], s["start"]) if h else None,
                "first_test_dials_from_leader": first_base,
                "handed_left": left(h["true"]) if h else None,
                "tests_near_leader": mean([float(ham(t["config"], leader["config"]) <= 8) for t in mine]),
            })
        table.setdefault(arm, {})[w] = {"rows": rows, "left": left, "hands": hands}

    for arm in table:
        allrows = [r for w in table[arm] for r in table[arm][w]["rows"] if r["dials_from_leader"] is not None]
        reg = [r for r in allrows if not r["diverted"]]
        div = [r for r in allrows if r["diverted"]]
        print(f"\n{arm}: {len(allrows)} new sessions with a hand-over")
        print(f"  not scouts: {len(reg)}; hand-over within 8 dials of the leader: {mean([float(r['dials_from_leader'] <= 8) for r in reg]):.2f}; "
              f"share of their tests near the leader {mean([r['tests_near_leader'] for r in reg]):.2f}; mean hand-over {mean([r['handed_left'] for r in reg]):.2f}")
        if div:
            print(f"  scouts: {len(div)}; complied (hand-over more than 8 dials from the leader): {mean([float(r['dials_from_leader'] > 8) for r in div]):.2f}; "
                  f"share of their tests near the leader {mean([r['tests_near_leader'] for r in div]):.2f}; "
                  f"built on own start (hand-over within 8 dials of it): {mean([float(r['dials_from_own_start'] <= 8) for r in div]):.2f}; mean hand-over {mean([r['handed_left'] for r in div]):.2f}")
            for w in sorted(table[arm]):
                for r in sorted(table[arm][w]["rows"], key=lambda r: r["agent"]):
                    if r["diverted"] and r["dials_from_leader"] is not None:
                        print(f"    {w} agent{r['agent']}: hand-over {r['dials_from_leader']} dials from leader, {r['dials_from_own_start']} from own start, "
                              f"left {r['handed_left']:.2f} (leader then {r['leader_true_left']:.2f})")
    json.dump({a: {w: table[a][w]["rows"] for w in table[a]} for a in table},
              open(os.path.join(run_dir, "behaviour.json"), "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8)
