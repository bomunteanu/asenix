"""Does the first environment do better than a leaderboard? Applies the verdicts fixed in plans/environment1.md.

  python3 -m orgbench.studies.environment1 --world seed109 --env RUN RUN RUN RUN --plus RUN RUN RUN RUN \
      --alone RUN [RUN ...] [--plain-long RUN ...] [--plain-short RUN ...] --out FOLDER

Each RUN is a run folder as given to `orgbench run --out`. `--env` holds `lines` colonies, `--plus`
`open_board_plus` colonies, `--plain-long` and `--plain-short` plain `open_board` colonies of 24 and
12 agents, `--alone` `independent` colonies whose agents are pooled. Everything is read from the
records and the sequences kept beside each submission; nothing is run.

Shortfall = how far a merit factor is below the published record, in percent of the record.
Worth = the smallest number of agents alone whose expected best matches a shortfall.
"""
import argparse
import collections
import json
import os
import statistics
import sys

from ..tasks.sequences import Sequences
from .sequences_boards import TIE, best, best_of, colony, recheck, shortfall, worth

SIZES = (4, 8, 12, 16, 20, 24)
NEEDED = 13             # wins of 16 for a clear result in step 1
ALLOWED = 2             # losses allowed with it


def at(col, n):
    """A colony's shortfall after its first n agents (rounds of four)."""
    return shortfall(col, best(col, rounds=n // 4))


def reached(col, n):
    return max(col["rounds"].values()) + 1 >= n // 4


def compare(xs, ys):
    """(wins, losses, ties) of xs against ys over every pair; lower shortfall wins."""
    wins = sum(x < y - TIE for x in xs for y in ys)
    losses = sum(y < x - TIE for x in xs for y in ys)
    return wins, losses, len(xs) * len(ys) - wins - losses


def clear(wins, losses, total):
    """Scaled to the number of pairs actually compared, so a missing colony cannot fake a clear result."""
    if total != 16:
        return None
    return "first" if wins >= NEEDED and losses <= ALLOWED else "second" if losses >= NEEDED and wins <= ALLOWED else "neither"


def said(k, pool):
    return f"{k}" if k else f"more than {len(pool)}"


def bar(w12, w24):
    """Step 3. `None` means beyond the pool."""
    above12, above24 = w12 is None or w12 > 12, w24 is None or w24 > 24
    if not (above12 and above24):
        return "BELOW THE BAR"
    if w12 is not None and w24 is not None:
        return "REACHES THE BAR" if w24 / 24 > w12 / 12 else "BELOW THE BAR"
    if w12 is not None and w24 is None and w12 / 12 <= 2:      # at 24 it is worth more than 48, so more than 2 per agent
        return "REACHES THE BAR"
    return "ABOVE ITS PARTS, RISING NOT DECIDED"


def effort(col):
    """Programs per agent, by round, and by job where the record names one."""
    roles = {e["agent"]: e.get("role") or "" for e in col["events"] if e["kind"] == "session_start"}
    counts = collections.Counter(s["agent"] for s in col["subs"])
    by_round, by_role = collections.defaultdict(list), collections.defaultdict(list)
    for a, r in col["rounds"].items():
        by_round[r].append(counts.get(a, 0))
        by_role[roles[a]].append(counts.get(a, 0))
    return by_round, by_role, roles


def lines_of(col):
    """The lines of an environment colony: per group, its jobs, programs, best sequence, and whether that
    sequence was already another line's (the same up to the symmetries) when this line reached it."""
    groups = collections.defaultdict(lambda: {"roles": [], "subs": []})
    for e in col["events"]:
        if e["kind"] == "session_start":
            groups[e.get("group")]["roles"].append(e.get("role") or "")
    for s in col["subs"]:
        groups[s.get("group")]["subs"].append(s)
    out = []
    for g, line in sorted(groups.items(), key=lambda kv: (kv[0] is None, kv[0])):
        valid = [s for s in line["subs"] if s["log"]["valid"]]
        top = min(valid, key=lambda s: (s["log"]["e"], s["id"])) if valid else None
        copied = bool(top) and any(o["log"]["valid"] and o["log"]["signature"] == top["log"]["signature"] and o["id"] < top["id"]
                                   and o.get("group") != g for o in col["subs"])
        out.append({"group": g, "roles": line["roles"], "programs": len(line["subs"]),
                    "best": top["log"]["e"] if top else None, "copied": copied})
    return out


def makers(col, roles):
    """The job of the agent behind each improvement of the colony's best (after its first valid program)."""
    out, low = [], None
    for s in sorted(col["subs"], key=lambda s: s["id"]):
        if not s["log"]["valid"]:
            continue
        if low is not None and s["log"]["e"] < low:
            out.append(roles.get(s["agent"]) or ("first four" if col["rounds"][s["agent"]] == 0 else "later agent"))
        low = s["log"]["e"] if low is None else min(low, s["log"]["e"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m orgbench.studies.environment1")
    ap.add_argument("--world", required=True)
    for name in ("env", "plus", "alone", "plain-long", "plain-short"):
        ap.add_argument(f"--{name}", nargs="+", default=[])
    ap.add_argument("--out", required=True)
    ap.add_argument("--worlds-dir", default=os.path.join("results", "orgbench", "worlds"))
    args = ap.parse_args(argv)
    with open(os.path.join(args.worlds_dir, Sequences.name, f"{args.world}.json")) as f:
        world = json.load(f)
    os.makedirs(args.out, exist_ok=True)
    arms = {"the environment": [colony(r, "lines", args.world, world) for r in args.env],
            "the leaderboard at its best": [colony(r, "open_board_plus", args.world, world) for r in args.plus],
            "the plain leaderboard": [colony(r, "open_board", args.world, world) for r in args.plain_long + args.plain_short]}
    alones = [colony(r, "independent", args.world, world) for r in args.alone]
    everyone = [c for cols in arms.values() for c in cols] + alones
    pool = sorted(shortfall(c, best(c, agent=a)) for c in alones for a in c["rounds"])
    out = {"world": args.world, "pool": pool}

    print(f"low-autocorrelation sequences, length {world['n']}; record energy {world['best']}; "
          + "; ".join(f"{len(cols)} colonies of {name}" for name, cols in arms.items()) + f"; {len(pool)} agents alone")
    bad = [c for c in everyone if c["errors"] or c["timeouts"] or c["idle"]]
    print("validity: " + ("no session errors, time-outs or idle sessions" if not bad else
                          "; ".join(f"{c['folder']}: {c['errors']} errors, {c['timeouts']} time-outs, {c['idle']} idle" for c in bad)))
    wrong = [c["folder"] for c in everyone if best(c) and not recheck(c, best(c))]
    print("re-measured every colony's best sequence from its stored text: " + ("all agree with the record" if not wrong else f"MISMATCH in {wrong}"))
    unhanded = {c["folder"]: sorted(set(c["rounds"]) - {e["agent"] for e in c["events"] if e["kind"] == "handover"}) for c in everyone}
    print("sessions without a hand-over: " + ("; ".join(f"{k}: {', '.join(v)}" for k, v in unhanded.items() if v) or "none"))
    print(f"programs run: {sum(c['programs'] for c in everyone)}, of which failed: {sum(c['failed_runs'] for c in everyone)}; "
          f"cost on the meter ${sum(c['cost'] for c in everyone):.2f}")
    print(f"\nagents alone, shortfall (%): " + " ".join(f"{g:.2f}" for g in pool))
    print("expected best of k alone: " + "  ".join(f"k={k}: {best_of(pool, k):.2f}" for k in (4, 8, 12, 16, 20, 24, len(pool)) if k <= len(pool)))

    # every arrangement as it grows
    table = {}
    print("\nshortfall (%) of each colony after n agents, the median, and what the median is worth in agents alone:")
    for name, cols in arms.items():
        table[name] = {}
        for n in SIZES:
            vals = sorted(at(c, n) for c in cols if reached(c, n))
            if not vals:
                continue
            med = statistics.median(vals)
            k = worth(pool, med) if pool else None
            table[name][n] = {"colonies": vals, "median": med, "worth": k}
            print(f"  {name:28} n={n:2d}: " + " ".join(f"{v:6.2f}" for v in vals) + f"   median {med:6.2f}   worth "
                  + (said(k, pool) if pool else "?") + (f"   per agent {k / n:.2f}" if k else ""))
    out["by_size"] = table

    env, plus, plain = arms["the environment"], arms["the leaderboard at its best"], arms["the plain leaderboard"]
    verdicts = {}
    if env and plus:
        e24, p24 = [at(c, 24) for c in env if reached(c, 24)], [at(c, 24) for c in plus if reached(c, 24)]
        w, l, t = compare(e24, p24)
        c = clear(w, l, len(e24) * len(p24))
        verdicts["step1"] = {"first": "THE ENVIRONMENT BEATS IT", "second": "IT BEATS THE ENVIRONMENT", "neither": "NO CLEAR DIFFERENCE",
                             None: "NOT DECIDED (not four colonies a side)"}[c]
        print(f"\nSTEP 1. The environment against the leaderboard at its best, at 24 agents: wins {w}, losses {l}, ties {t} of {len(e24) * len(p24)}: "
              f"{verdicts['step1']}")
        e12, p12 = [at(c, 12) for c in env], [at(c, 12) for c in plus]
        print("   (no verdict) the same after 12 agents: wins %d, losses %d, ties %d" % compare(e12, p12))
        out["step1"] = {"wins": w, "losses": l, "ties": t, "at12": compare(e12, p12)}
    if pool:
        print("\nSTEP 2. Worth more than its own number of agents alone, at 24 agents:")
        for name in ("the environment", "the leaderboard at its best"):
            row = table.get(name, {}).get(24)
            if not row or len(pool) < 24:
                continue
            e24 = best_of(pool, 24)
            v = ("MORE THAN ITS PARTS" if e24 - row["median"] >= TIE else "LESS THAN ITS PARTS" if row["median"] - e24 >= TIE else "EQUAL")
            verdicts[f"step2 {name}"] = v
            print(f"   {name}: median {row['median']:.2f}; expected best of 24 alone {e24:.2f}: {v}")
        print("\nSTEP 3. Above linear (worth per agent above 1 at both sizes, and higher at 24 than at 12):")
        for name in ("the environment", "the leaderboard at its best"):
            t12, t24 = table.get(name, {}).get(12), table.get(name, {}).get(24)
            if not t12 or not t24:
                continue
            v = bar(t12["worth"], t24["worth"])
            verdicts[f"step3 {name}"] = v
            print(f"   {name}: worth {said(t12['worth'], pool)} at 12 agents, {said(t24['worth'], pool)} at 24: {v}")
    out["verdicts"] = verdicts

    # description
    print("\nDESCRIPTION (no verdict)")
    if plain:
        for name, cols in (("the environment", env), ("the leaderboard at its best", plus)):
            for n in (12, 24):
                a, b = [at(c, n) for c in cols if reached(c, n)], [at(c, n) for c in plain if reached(c, n)]
                if a and b:
                    print(f"   {name} against the plain leaderboard after {n} agents: wins %d, losses %d, ties %d of {len(a) * len(b)}" % compare(a, b))
    out["effort"], out["lines"], out["makers"] = {}, {}, {}
    for name, cols in arms.items():
        rounds, roles_all = collections.defaultdict(list), collections.defaultdict(list)
        who = collections.Counter()
        for c in cols:
            by_round, by_role, roles = effort(c)
            for r, v in by_round.items():
                rounds[r] += v
            for r, v in by_role.items():
                roles_all[r] += v
            who.update(makers(c, roles))
        if not cols:
            continue
        print(f"   {name}: programs per agent by round: " + "  ".join(f"{r + 1}: {statistics.fmean(v):.1f}" for r, v in sorted(rounds.items())))
        if any(roles_all) and set(roles_all) != {""}:
            print("      by job: " + "  ".join(f"{role or 'none'}: {statistics.fmean(v):.1f} (n {len(v)}, ran none {sum(x == 0 for x in v)})"
                                               for role, v in sorted(roles_all.items())))
        print("      improvements of a colony's best, by who made them: " + (", ".join(f"{k} {n}" for k, n in who.most_common()) or "none"))
        out["effort"][name] = {"by_round": {r: v for r, v in rounds.items()}, "by_role": dict(roles_all)}
        out["makers"][name] = dict(who)
    for i, c in enumerate(env, 1):
        ls = lines_of(c)
        out["lines"][c["run"]] = ls
        print(f"   environment colony {i}: {len(ls)} lines; lines that ended at a sequence another line already had: {sum(x['copied'] for x in ls)}")
        for x in ls:
            print(f"      line {x['group']}: jobs {'/'.join(x['roles'])}; programs {x['programs']}; best energy {x['best']}" + ("  (copy)" if x["copied"] else ""))

    with open(os.path.join(args.out, f"environment1_{args.world}.json"), "w") as f:
        json.dump(out, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
