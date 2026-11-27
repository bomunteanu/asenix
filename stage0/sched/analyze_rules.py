"""Verifier and scouts against an unchanged control. See PLAN_rules1.md.

  python3 stage0/sched/analyze_rules.py results/sched/rules1 [results/sched/rules2 ...]

Every colony is a continued copy of the same open-board colony. "New" agents
are the ones registered after the continuation started. True scores come from
final_scores.json (held-out plus final episodes) when final_truth.py has been
run, otherwise from the 48 held-out episodes alone.
"""
import glob
import json
import os
import statistics
import sys

mean = lambda xs: statistics.fmean(xs) if xs else None  # noqa: E731
f1 = lambda v: "    -" if v is None else f"{v:5.1f}"  # noqa: E731
ORDER = ["control", "verify", "scouts", "improve", "improve_verify"]


def colony(path, truth):
    d = os.path.dirname(path)
    events = [json.loads(line) for line in open(path)]
    cut = max(i for i, e in enumerate(events) if e["kind"] == "lab_start")
    old, new = events[:cut], events[cut:]
    subs = {e["id"]: e for e in events if e["kind"] == "submission"}
    true_of = lambda sid: truth.get(subs[sid]["sha"], {}).get("truth", subs[sid]["held"])  # noqa: E731
    author = {}                                     # program -> who submitted it first
    for e in events:
        if e["kind"] == "submission":
            author.setdefault(e["sha"], e["agent"])
    hands_old = {e["agent"]: e for e in old if e["kind"] == "handover"}
    hands_new = {e["agent"]: e for e in new if e["kind"] == "handover"}
    entry = max(hands_old.values(), key=lambda h: h["estimate"])
    after = max({**hands_old, **hands_new}.values(), key=lambda h: h["estimate"])
    regs = [e for e in new if e["kind"] == "register"]
    scouts = {e["agent"] for e in regs if e.get("scout")}
    verified = {e["sha"]: e for e in events if e["kind"] == "verified"}
    rows = []
    for k, reg in enumerate(regs):
        name = reg["agent"]
        h = hands_new.get(name)
        f = os.path.join(d, f"session_{name}.json")
        c = (json.load(open(f)) if os.path.exists(f) else {}).get("claude") or {}
        sha = subs[h["id"]]["sha"] if h else None
        rows.append({"agent": name, "round": k // 4, "scout": name in scouts,
                     "subs": sum(s["agent"] == name for s in subs.values()),
                     "verifications": sum(e["kind"] == "verified" and e["agent"] == name for e in new),
                     "lookups": sum(e["kind"] == "verify_lookup" and e["agent"] == name for e in new),
                     "true": true_of(h["id"]) if h else None, "claim": h["estimate"] if h else None,
                     "unchanged": (author[sha] != name) if h else None,
                     "from_scout": (author[sha] in scouts and author[sha] != name) if h else None,
                     "handed_verified": (sha in verified) if h else None,
                     "cost": c.get("total_cost_usd") or 0.0, "denials": len(c.get("permission_denials") or []),
                     "error": bool(c.get("is_error")), "note": h["note"] if h else ""})
    handed = [r for r in rows if r["true"] is not None]
    lab = sorted((v for v in verified.values() if v["agent"] == "lab"), key=lambda v: -v["score"])
    best_verified = max(verified.values(), key=lambda v: v["score"]) if verified else None
    return {"entry_true": true_of(entry["id"]), "after_true": true_of(after["id"]), "gain": true_of(after["id"]) - true_of(entry["id"]),
            "pick_changed": subs[after["id"]]["sha"] != subs[entry["id"]]["sha"], "pick_by": after["agent"],
            "pick_by_scout": after["agent"] in scouts,
            "best_new_true": max((r["true"] for r in handed), default=None),
            "subs_per_agent": mean([r["subs"] for r in rows]),
            "subs_by_round": [mean([r["subs"] for r in rows if r["round"] == k]) for k in range(2)],
            "unchanged_share": mean([float(r["unchanged"]) for r in handed]),
            "verifications_per_agent": mean([r["verifications"] for r in rows]),
            "lookups_per_agent": mean([r["lookups"] for r in rows]),
            "handed_verified_share": mean([float(r["handed_verified"]) for r in handed]),
            "lab_first_by_verified": lab[0]["id"] if lab else None,
            "lab_first_by_practice": max(lab, key=lambda v: v["practice"])["id"] if lab else None,
            "best_verified": (best_verified["id"], best_verified["score"], true_of(best_verified["id"])) if best_verified else None,
            "claim_abs": mean([abs(r["claim"] - r["true"]) for r in handed]),
            "claim_bias": mean([r["claim"] - r["true"] for r in handed]),
            "scout_rows": [r for r in rows if r["scout"]],
            "nonscout_from_scout": sum(bool(r["from_scout"]) for r in rows if not r["scout"]),
            "cost": sum(r["cost"] for r in rows), "denials": sum(r["denials"] for r in rows),
            "errors": sum(r["error"] for r in rows), "sessions": len(rows), "handovers": len(handed), "rows": rows}


def main(run_dirs):
    run_dir, truth, missing = run_dirs[0], {}, []
    for rd in run_dirs:                             # arms from several runs that continue the same colonies
        path = os.path.join(rd, "final_scores.json")
        if os.path.exists(path):
            for w, v in json.load(open(path)).items():
                truth.setdefault(w, {}).update(v)
        else:
            missing.append(rd)
    if missing:
        print("NOTE: no final scores yet for " + ", ".join(missing) + "; their new programs fall back to the 48 held-out episodes")
    print("true scores: " + ("held-out plus final episodes" if truth else "48 held-out episodes only (final_truth.py not run yet)"))
    out = {}
    for p in sorted(q for rd in run_dirs for q in glob.glob(os.path.join(rd, "*", "world*", "events.jsonl"))):
        arm, w = p.split(os.sep)[-3], p.split(os.sep)[-2]
        out.setdefault(w, {})[arm] = colony(p, truth.get(w, {}))
    arms = [a for a in ORDER if any(a in out[w] for w in out)]
    worlds = sorted(out)
    col = lambda key, a: [out[w][a][key] for w in worlds if a in out[w] and out[w][a][key] is not None]  # noqa: E731

    def table(key, label):
        print(f"\n{label}")
        print("workshop   " + "  ".join(f"{a:>8}" for a in arms))
        for w in worlds:
            print(f"{w:10} " + "  ".join(f"{f1(out[w][a][key]):>8}" if a in out[w] else "       -" for a in arms))
        print(f"{'mean':10} " + "  ".join(f"{f1(mean(col(key, a))):>8}" for a in arms))

    print("pick at the start, true score: " + " ".join(f"{w} {f1(out[w][arms[0]]['entry_true'])}" for w in worlds))
    table("subs_per_agent", "WORK: programs tried per new agent (of 15)")
    table("unchanged_share", "WORK: share of new agents handing over a program they did not change")
    table("gain", "RESULT: true score of the owner's pick, after minus start")
    table("best_new_true", "best true score among the new agents' hand-overs")
    pairs = {}
    for key, label in (("subs_per_agent", "programs tried"), ("gain", "gain of the pick")):
        print(f"\npaired differences, {label} (positive = first arm higher):")
        for a, b in (("verify", "control"), ("scouts", "control"), ("verify", "scouts"), ("improve", "control"),
                     ("improve_verify", "improve"), ("improve_verify", "control")):
            if a in arms and b in arms:
                dd = [out[w][a][key] - out[w][b][key] for w in worlds if a in out[w] and b in out[w]]
                clear = len(dd) >= 4 and (all(x > 0 for x in dd) or all(x < 0 for x in dd)) and abs(mean(dd)) >= 3
                pairs[f"{key}:{a}-{b}"] = {"per_world": dd, "mean": mean(dd), "clear": clear}
                print(f"  {a} - {b}: " + " ".join(f"{x:+.1f}" for x in dd) + f"   mean {mean(dd):+.1f}   {'CLEAR' if clear else 'not distinguishable at this size'}")
    print("\nby arm, mean over workshops:")
    for key in ("subs_by_round", "verifications_per_agent", "lookups_per_agent", "handed_verified_share", "claim_abs", "claim_bias"):
        if key == "subs_by_round":
            print(f"  {'programs tried, round 4 / 5':32}" + "   ".join(
                f"{a} {f1(mean([out[w][a][key][0] for w in worlds if a in out[w] and out[w][a][key][0] is not None]))} /"
                f"{f1(mean([out[w][a][key][1] for w in worlds if a in out[w] and out[w][a][key][1] is not None]))}" for a in arms))
        else:
            print(f"  {key:32}" + "   ".join(f"{a} {f1(mean([float(x) for x in col(key, a)]))}" for a in arms))
    print("\nwho made the owner's pick, and did it change:")
    for w in worlds:
        print(f"  {w}: " + " | ".join(f"{a}: {'changed' if out[w][a]['pick_changed'] else 'same'} ({out[w][a]['pick_by']}"
                                      f"{', a scout' if out[w][a]['pick_by_scout'] else ''})" for a in arms if a in out[w]))
    if "verify" in arms:
        print("\nverifier: first among the lab's own checks by verified score vs by practice score; best verified program (id, verified, true):")
        for w in worlds:
            v = out[w].get("verify")
            if v:
                print(f"  {w}: by verified #{v['lab_first_by_verified']}, by practice #{v['lab_first_by_practice']}; best verified {v['best_verified']}")
    if "scouts" in arms:
        print("\nscouts (true score of the hand-over against the pick at the start):")
        for w in worlds:
            s = out[w].get("scouts")
            if s:
                print(f"  {w} start {f1(s['entry_true'])}: " + ", ".join(f"{r['agent'].split('agent')[1]}: {f1(r['true'])} ({r['subs']} tried)" for r in s["scout_rows"])
                      + f"; non-scouts handing over a scout's program: {s['nonscout_from_scout']}")
    tot = lambda key: sum(out[w][a][key] for w in out for a in out[w])  # noqa: E731
    print(f"\nnew sessions {tot('sessions')}, hand-overs {tot('handovers')}, session errors {tot('errors')}, refused commands {tot('denials')}, cost ${tot('cost'):.2f}")
    for a in arms:
        print(f"  {a}: cost ${sum(out[w][a]['cost'] for w in worlds if a in out[w]):.2f}")
    json.dump({"colonies": out, "pairs": pairs}, open(os.path.join(run_dirs[-1], "rules.json"), "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1:])
