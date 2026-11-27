"""The report of a run: both scores of every finished colony, every organization's paired
difference from the best reference organization, and what each organization did.

A run folder holds one colony per TASK/ORGANIZATION/WORLD, each with its record.jsonl.
"""
import glob
import os
import statistics

from . import record, scoring
from .organizations import REFERENCES

SCORES = (("delivered", "Delivered score: the organization's own pick"),
          ("best_produced", "Best produced: the best program anywhere in the record"))


def load(run_dir):
    """({task: {organization: {world: events}}} of finished colonies, [folders of unfinished ones])."""
    done, unfinished = {}, []
    for path in sorted(glob.glob(os.path.join(run_dir, "*", "*", "*", "record.jsonl"))):
        events = record.read(path)
        start = next((e for e in events if e["kind"] == "colony_start"), None)
        if start is None or not any(e["kind"] == "colony_end" for e in events):
            unfinished.append(os.path.dirname(path))
            continue
        done.setdefault(start["task"], {}).setdefault(start["organization"], {})[start["world"]] = events
    return done, unfinished


def report(run_dir):
    """The report as text."""
    done, unfinished = load(run_dir)
    out = []
    if not done:
        out.append(f"No finished colony in {run_dir}.")
    headline = {}                                   # organization -> [differences per task] against each task's best reference
    for task, orgs in sorted(done.items()):
        worlds = sorted({w for by_world in orgs.values() for w in by_world})
        score = {key: {o: {w: scoring.scores(ev)[key] for w, ev in by_world.items()} for o, by_world in orgs.items()}
                 for key, _ in SCORES}
        order = [o for o in REFERENCES if o in orgs] + sorted(o for o in orgs if o not in REFERENCES)
        out.append(f"TASK {task}: {len(worlds)} world(s); scores on the held-out set "
                   "(0 = the starting point, 100 = the task's reference)")
        for key, title in SCORES:
            out.append(f"\n{title}")
            out.append(f"  {'organization':14}" + "".join(f"{w:>9}" for w in worlds) + f"{'mean':>9}")
            for o in order:
                vals = score[key][o]
                out.append(f"  {o:14}" + "".join(f"{_num(vals.get(w)):>9}" for w in worlds) + f"{_num(_mean(vals.values())):>9}")
        refs = [o for o in REFERENCES if o in orgs]
        if not refs:
            out.append("\nNo reference organization in this run, so no paired comparison.")
        elif len(orgs) > 1:
            best = max(refs, key=lambda o: _mean(score["delivered"][o].values()))
            for key, title in SCORES:
                out.append(f"\nPaired differences in the {key.replace('_', ' ')} score against {best}, the best reference "
                           "by mean delivered score (90% interval from resampling worlds):")
                for o in order:
                    ws, diffs = scoring.paired(score[key][o], score[key][best])
                    if key == "delivered" and diffs:
                        headline.setdefault(o, []).append(diffs)     # the best reference counts as 0 against itself
                    if o == best or not diffs:
                        continue
                    out.append(f"  {o:14}" + "  ".join(f"{w} {d:+.1f}" for w, d in zip(ws, diffs))
                               + f"   mean {_mean(diffs):+.1f}   {_verdict([diffs])}")
        out.append("\nWhat each organization did (mean over worlds). idle: sessions that never used the lab (a launch "
                   "or brief failure; should be 0). programs: submissions, in all and per session; "
                   "unchanged: share of hand-overs of a program the agent did not write; distinct: different programs "
                   "handed over in the last round; claim error and bias: claimed minus true score of hand-overs; "
                   "fetched: programs fetched from another agent.")
        columns = (("sessions", "sessions", 1), ("idle", "idle_sessions", 1), ("programs", "submissions", 1), ("per sess.", "programs_per_session", 1),
                   ("unchanged", "unchanged_share", 2), ("distinct", "distinct_last_round", 1), ("claim err", "claim_error", 1),
                   ("bias", "claim_bias", 1), ("fetched", "fetched_others", 1), ("cost $", "cost_usd", 2))
        out.append(f"  {'organization':14}" + "".join(f"{title:>10}" for title, _, _ in columns))
        for o in order:
            ps = [scoring.process(ev) for ev in orgs[o].values()]
            out.append(f"  {o:14}" + "".join(f"{_num(_mean(p[k] for p in ps if p[k] is not None), d):>10}" for _, k, d in columns))
        tags = {o: sorted({t for ev in orgs[o].values() for t in scoring.process(ev)["tags_last_round"]}) for o in order}
        if any(tags.values()):
            out.append("  approaches among last-round hand-overs: " + "; ".join(f"{o} {','.join(t) or '-'}" for o, t in tags.items()))
        out.append("")
    if len(done) > 1:
        out.append("HEADLINE: delivered score against each task's best reference, averaged over tasks:")
        for o, per_task in sorted(headline.items()):
            if len(per_task) == len(done):
                mean = statistics.fmean(statistics.fmean(d) for d in per_task)
                out.append(f"  {o:14} mean {mean:+.1f}   {_verdict(per_task)}")
        out.append("")
    if unfinished:
        out.append("Unfinished colonies (run the same command again to resume): " + ", ".join(unfinished))
    return "\n".join(out).rstrip() + "\n"


def _verdict(diffs_by_task):
    iv, says = scoring.verdict(diffs_by_task)
    return says if iv is None else f"[{iv[0]:+.1f}, {iv[1]:+.1f}]: {says}"


def _mean(xs):
    xs = list(xs)
    return statistics.fmean(xs) if xs else None


def _num(x, digits=1):
    return "-" if x is None else f"{x:.{digits}f}"
