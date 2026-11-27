"""Does a leaderboard break on low-autocorrelation sequences? Applies the verdicts fixed in plans/sequences.md.

  python3 -m orgbench.studies.sequences_boards --world seed109 \
      --long RUN RUN RUN RUN --short RUN RUN RUN RUN --alone RUN [RUN ...] --solo RUN RUN --out FOLDER

Each RUN is a run folder as given to `orgbench run --out`. Long and short boards are
`open_board` colonies (24 and 12 agents), `--alone` holds `independent` colonies whose agents
are pooled, `--solo` holds `solo_long` colonies. Everything is read from the records and the
sequences kept beside each submission; nothing is run.

Shortfall = how far a merit factor is below the published record, in percent of the
record: 100 * (1 - record energy / energy). Smaller is better; 0 matches the record.
"""
import argparse
import json
import os
import statistics
import sys

from .. import scoring
from ..tasks.sequences import Sequences, labs

TIE = 1e-9              # energies are whole numbers, so two shortfalls are equal only when the energies are equal
MARK = 3                # rounds of four that make a board of twelve


def colony(run, org, world_name, world):
    folder = os.path.join(run, "sequences", org, world_name)
    with open(os.path.join(folder, "record.jsonl")) as f:
        events = [json.loads(line) for line in f]
    if not any(e["kind"] == "colony_end" for e in events):
        sys.exit(f"{folder} is not finished")
    rounds = {e["agent"]: e["round"] for e in events if e["kind"] == "session_start"}
    subs = [e for e in events if e["kind"] == "submission"]
    ends = [e for e in events if e["kind"] == "session_end"]
    process = scoring.process(events)
    return {"run": run, "folder": folder, "events": events, "rounds": rounds, "subs": subs, "world": world,
            "sessions": len(rounds), "idle": process["idle_sessions"], "cost": process["cost_usd"],
            "errors": sum(bool(e.get("is_error")) for e in ends), "timeouts": sum(bool(e.get("timed_out")) for e in ends),
            "retries": sum((e.get("attempts") or 1) - 1 for e in ends),
            "failed_runs": sum(not s["log"]["valid"] for s in subs), "programs": len(subs)}


def best(col, rounds=None, agent=None):
    """The best valid submission of a colony (optionally only of the first `rounds` rounds, or of one agent), or None."""
    pool = [s for s in col["subs"] if s["log"]["valid"]
            and (rounds is None or col["rounds"][s["agent"]] < rounds) and (agent is None or s["agent"] == agent)]
    return min(pool, key=lambda s: s["log"]["e"]) if pool else None


def shortfall(col, sub):
    """In percent of the record merit factor. A colony with no valid sequence keeps the starting pattern."""
    e = sub["log"]["e"] if sub else col["world"]["start"]
    return 100 * (1 - col["world"]["best"] / e)


def recheck(col, sub):
    """Measure the kept sequence again from its stored text; it must give the recorded energy."""
    with open(os.path.join(col["folder"], "subs", str(sub["id"]), "result.json")) as f:
        kept = json.load(f)
    seq, _ = labs.validate(kept["sequence"], col["world"]["n"])
    return labs.energy(seq) == sub["log"]["e"]


def best_of(shortfalls, k):
    """Expected smallest of k drawn without replacement from the list (exact)."""
    s, n = sorted(shortfalls), len(shortfalls)
    ways = _choose(n, k)
    return sum(s[i] * _choose(n - i - 1, k - 1) for i in range(n - k + 1)) / ways


def _choose(n, k):
    if k < 0 or k > n:
        return 0
    out = 1
    for i in range(k):
        out = out * (n - i) // (i + 1)
    return out


def worth(shortfalls, value):
    """The smallest k whose expected best of k agents alone is as good as `value`, or None."""
    return next((k for k in range(1, len(shortfalls) + 1) if best_of(shortfalls, k) <= value + TIE), None)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m orgbench.studies.sequences_boards")
    ap.add_argument("--world", required=True)
    ap.add_argument("--long", nargs="+", default=[])
    ap.add_argument("--short", nargs="+", default=[])
    ap.add_argument("--alone", nargs="+", default=[])
    ap.add_argument("--solo", nargs="+", default=[])
    ap.add_argument("--out", required=True)
    ap.add_argument("--worlds-dir", default=os.path.join("results", "orgbench", "worlds"))
    args = ap.parse_args(argv)
    with open(os.path.join(args.worlds_dir, Sequences.name, f"{args.world}.json")) as f:
        world = json.load(f)
    os.makedirs(args.out, exist_ok=True)
    longs = [colony(r, "open_board", args.world, world) for r in args.long]
    shorts = [colony(r, "open_board", args.world, world) for r in args.short]
    alones = [colony(r, "independent", args.world, world) for r in args.alone]
    solos = [colony(r, "solo_long", args.world, world) for r in args.solo]
    everyone = longs + shorts + alones + solos
    out = {"world": args.world, "n": world["n"], "record": world["best"]}

    print(f"low-autocorrelation sequences, length {world['n']}; published record energy {world['best']} "
          f"(merit factor {labs.merit(world['n'], world['best']):.4f}); "
          f"{len(longs)} long boards, {len(shorts)} short boards, {sum(c['sessions'] for c in alones)} agents alone, {len(solos)} long agents")
    bad = [c for c in everyone if c["errors"] or c["timeouts"] or c["idle"]]
    print("validity: " + ("no session errors, time-outs or idle sessions" if not bad else
                          "; ".join(f"{c['folder']}: {c['errors']} errors, {c['timeouts']} time-outs, {c['idle']} idle" for c in bad)))
    tops = [(c, best(c)) for c in everyone]
    wrong = [c["folder"] for c, s in tops if s and not recheck(c, s)]
    print("re-measured every colony's best sequence from its stored text: " + ("all agree with the record" if not wrong else f"MISMATCH in {wrong}"))
    print(f"programs run: {sum(c['programs'] for c in everyone)}, of which failed (no sequence): {sum(c['failed_runs'] for c in everyone)}; "
          f"cost on the meter ${sum(c['cost'] for c in everyone):.2f}")

    # boards at the 12-agent mark: every short board, and every long board after its third round
    boards = [("long " + str(i + 1), c) for i, c in enumerate(longs)] + [("short " + str(i + 1), c) for i, c in enumerate(shorts)]
    at12 = {name: shortfall(c, best(c, rounds=MARK)) for name, c in boards}
    sig12 = {name: (best(c, rounds=MARK) or {"log": {"signature": "starting pattern"}})["log"]["signature"] for name, c in boards}
    by_round = {name: [shortfall(c, best(c, rounds=r + 1)) for r in range(max(c["rounds"].values()) + 1)] for name, c in boards}
    at24 = {name: shortfall(c, best(c)) for name, c in boards if name.startswith("long")}
    print("\nshortfall from the record (%), after each round of four agents:")
    for name, c in boards:
        print(f"  {name:8} " + "  ".join(f"{g:6.3f}" for g in by_round[name]) + f"    sequence at 12 agents: {sig12[name]}")
    values = list(at12.values())
    out.update({"at12": at12, "at24": at24, "by_round": by_round, "signatures_at12": sig12})

    if values and sum(g <= TIE for g in values) * 2 >= len(values):
        print("\nVOID: at least half of the boards are at the record after twelve agents; the problem is too easy at this size")
        out["verdict"] = "VOID"
    else:
        # Q1: a fresh start against continuing
        q1 = {}
        print("\nQ1. A fresh start against continuing (gain in shortfall points from the 12-agent mark):")
        for name in at24:
            others = [g for other, g in at12.items() if other != name]
            c_j = at12[name] - at24[name]
            r_j = at12[name] - statistics.fmean(min(at12[name], g) for g in others)
            q1[name] = {"continuing": c_j, "fresh": r_j,
                        "winner": "fresh" if r_j - c_j >= TIE else "continuing" if c_j - r_j >= TIE else "tie"}
            print(f"  {name}: its agents 13 to 24 gained {c_j:.3f}; a second fresh board would have gained {r_j:.3f} in expectation: {q1[name]['winner']}")
        winners = [v["winner"] for v in q1.values()]
        q1_verdict = ("RESTART WINS" if winners and all(w == "fresh" for w in winners) else
                      "CONTINUING WINS" if winners and all(w == "continuing" for w in winners) else "MIXED")
        print(f"  {q1_verdict}")
        out["q1"], out["q1_verdict"] = q1, q1_verdict

        # Q2: a board against its agents working alone
        q2_verdict = None
        if alones:
            pool = [shortfall(c, best(c, agent=a)) for c in alones for a in sorted(c["rounds"])]
            median12 = statistics.median(values)
            e12 = best_of(pool, min(12, len(pool)))
            q2_verdict = ("MORE THAN ITS PARTS" if e12 - median12 >= TIE else "LESS THAN ITS PARTS" if median12 - e12 >= TIE else "EQUAL TO ITS PARTS")
            k12 = worth(pool, median12)
            print(f"\nQ2. A board against agents alone ({len(pool)} in the pool; their shortfalls: " + " ".join(f"{g:.2f}" for g in sorted(pool)) + ")")
            print(f"  median board of twelve: {median12:.3f}; expected best of twelve alone: {e12:.3f}: {q2_verdict}")
            print("  a board of twelve is worth " + (f"{k12} agents alone" if k12 else f"more than {len(pool)} agents alone"))
            out.update({"alone": sorted(pool), "median12": median12, "e12": e12, "worth12": k12, "q2_verdict": q2_verdict})
            if at24:
                median24 = statistics.median(at24.values())
                k24 = worth(pool, median24)
                print(f"  median long board (24 agents): {median24:.3f}; best of all {len(pool)} alone: {min(pool):.3f}; "
                      "a long board is worth " + (f"{k24} agents alone" if k24 else f"more than {len(pool)} agents alone"))
                out.update({"median24": median24, "worth24": k24})

        # Q3: do identical boards end in different places?
        late = statistics.median(by_round[name][0] - by_round[name][MARK - 1] for name, _ in boards)
        spread = max(values) - min(values)
        print(f"\nQ3. Boards at twelve agents: {' '.join(f'{g:.3f}' for g in sorted(values))}; range {spread:.3f}; "
              f"{len(set(sig12.values()))} distinct sequences among {len(values)} boards; "
              f"median gain from agents 5 to 12: {late:.3f}" + ("  (range more than twice that gain)" if spread > 2 * late else ""))
        out.update({"range12": spread, "distinct12": len(set(sig12.values())), "late_gain": late})

        # Q4: one agent with the same work
        if solos:
            one = [shortfall(c, best(c)) for c in solos]
            print(f"\nQ4. One agent with twelve sessions' budget: {' '.join(f'{g:.3f}' for g in one)} (median board of twelve: {statistics.median(values):.3f})")
            out["solo"] = one

        breaks = q1_verdict == "RESTART WINS" or q2_verdict == "LESS THAN ITS PARTS"
        holds = q1_verdict == "CONTINUING WINS" and q2_verdict == "MORE THAN ITS PARTS"
        out["verdict"] = "THE LEADERBOARD BREAKS" if breaks else "IT DOES NOT BREAK" if holds else "UNDECIDED"
        print(f"\nVERDICT: {out['verdict']}")

    with open(os.path.join(args.out, f"sequences_boards_{args.world}.json"), "w") as f:
        json.dump(out, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
