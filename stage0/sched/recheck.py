"""Re-run each colony's picked hand-over on an idle machine and compare with the
score recorded during the run. A gap would mean machine load leaked into scores.

  python3 stage0/sched/recheck.py results/sched/compare1
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "sandbox"))
import problem as P  # noqa: E402
import sandbox_run  # noqa: E402
import sim  # noqa: E402


def rescore(sub_dir, cases):
    payload = [{"id": c["id"], "episode": c["episode"], "feedback": False} for c in cases]
    res = sandbox_run.evaluate(sub_dir, payload, P.CPU_LIMIT)
    held = [c for c in cases if c["set"] == "held"]
    costs, died = [], 0
    for c in held:
        r = res.get(c["id"])
        order = r["order"] if r else None
        ok = isinstance(order, list) and sorted(order) == list(range(len(c["episode"]["jobs"])))
        costs.append(sim.order_cost(c["episode"], order) if ok else None)
        died += bool(r and r["died"])
    return round(P.set_score(costs, held), 1), died


def main(run_dir):
    comp = json.load(open(os.path.join(run_dir, "compare.json")))["colonies"]
    worst = 0.0
    for w in sorted(comp):
        cases = json.load(open(os.path.join(run_dir, "worlds", f"{w}.json")))["cases"]
        for arm, col in comp[w].items():
            events = [json.loads(l) for l in open(os.path.join(run_dir, arm, w, "events.jsonl"))]
            hands = {}
            for e in events:
                if e["kind"] == "handover":
                    hands[e["agent"]] = e
            pick = max(hands.values(), key=lambda h: h["estimate"])
            sub = next(e for e in events if e["kind"] == "submission" and e["id"] == pick["id"])
            again, died = rescore(os.path.join(run_dir, arm, w, "subs", str(pick["id"])), cases)
            worst = max(worst, abs(again - sub["held"]))
            print(f"{w} {arm:9} sub {pick['id']:4}  recorded {sub['held']:6.1f} (died {sub['died']})  re-run {again:6.1f} (died {died})", flush=True)
    print(f"largest gap {worst:.1f}")


if __name__ == "__main__":
    main(sys.argv[1])
