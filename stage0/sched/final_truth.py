"""True scores on a larger set nobody was shown: the world's held-out episodes
plus fresh "final" episodes (built with build_extra.py after the run).

  python3 stage0/sched/final_truth.py RUN_DIR SOURCE_RUN_DIR

Every program that anyone handed over, in any arm, is run once on the final
episodes in the sandbox. Writes RUN_DIR/final_scores.json:
  {world: {sha: {"held": ..., "final": ..., "truth": ...}}}
where truth is the score on held-out and final episodes together.
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import problem as P  # noqa: E402
import sandbox_run  # noqa: E402
from problem import sim  # noqa: E402


def main(run_dir, source_dir):
    out_path = os.path.join(run_dir, "final_scores.json")
    scores = json.load(open(out_path)) if os.path.exists(out_path) else {}
    for world_path in sorted(glob.glob(os.path.join(run_dir, "worlds", "world*_final.json"))):
        w = os.path.basename(world_path).split("_")[0]
        final = json.load(open(world_path))["cases"]
        held = [c for c in json.load(open(os.path.join(source_dir, "worlds", f"{w}.json")))["cases"] if c["set"] == "held"]
        todo = {}                                   # sha -> (folder of the program, its submission record)
        for path in sorted(glob.glob(os.path.join(run_dir, "*", w, "events.jsonl"))):
            events = [json.loads(line) for line in open(path)]
            subs = {e["id"]: e for e in events if e["kind"] == "submission"}
            for e in events:
                if e["kind"] == "handover":
                    s = subs[e["id"]]
                    todo.setdefault(s["sha"], (os.path.join(os.path.dirname(path), "subs", str(s["id"])), s))
        done = scores.setdefault(w, {})
        for sha, (folder, s) in sorted(todo.items()):
            if sha in done:
                continue
            payload = [{"id": c["id"], "episode": c["episode"], "feedback": False} for c in final]
            res = sandbox_run.evaluate(folder, payload, P.CPU_LIMIT, workers=8, timeout=900)
            costs = []
            for c in final:
                r = res.get(c["id"])
                order = r["order"] if r else None
                ok = isinstance(order, list) and sorted(order) == list(range(len(c["episode"]["jobs"])))
                costs.append(sim.order_cost(c["episode"], order) if ok else None)
            done[sha] = {"held": round(P.set_score(s["held_costs"], held), 1), "final": round(P.set_score(costs, final), 1),
                         "truth": round(P.set_score(s["held_costs"] + costs, held + final), 1)}
            print(w, sha, done[sha], flush=True)
            with open(out_path, "w") as f:
                json.dump(scores, f, indent=1)
    print("programs scored:", {w: len(v) for w, v in scores.items()})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
