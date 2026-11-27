"""Runs one colony: one organization on one world of one task, from the first round to the final answer.

The colony's folder holds its record (record.jsonl), the programs (subs/ID/)
and what each session reported (sessions/NAME.json). Agents work in folders
under `work`, which must lie outside any repository, holding only the task's
starting files, lab.py and the lab's address and the agent's token.

Resuming is running again on the same folder. The record says what is done:
finished rounds and sessions are skipped; a session cut off midway runs again,
in a fresh folder, with what is left of its allowances; a round's assignment, the
lab's re-test, the hook between rounds and the final selection run once.

For an organization that divides the map, the task divides it once per colony from
the seed `division` (recorded in the header and as a "division" event); each agent's
context then holds its part (its group) and the division.
"""
import json
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

from . import agents, brief, scoring
from .lab_server import Lab, serve
from .organization import AgentSpec, Budget, validate
from .record import Record

LAB_TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_tool", "lab.py")


def run_colony(task, org, world_name, world, agent, folder, work, budget=Budget(), log=print, division=1):
    """Run (or resume) the colony in `folder` and return its scores. `division`: the seed of the division of the
    map, for organizations that divide it."""
    record = Record(os.path.join(folder, "record.jsonl"))
    try:
        schedule = validate(org.schedule(budget), budget)
        if org.verifier and "verify" not in world["sets"]:
            raise ValueError(f"{org.name} uses the verifier, and world {world_name} has no verify set")
        header = {"task": task.name, "organization": org.name, "world": world_name, "agent": agent.kind,
                  "budget": asdict(budget)}
        n = org.divides(budget)
        parts = task.division(world, n, division) if n else None
        if n:
            header["division"] = division
        started = record.of("colony_start")
        if started and any(started[0][k] != v for k, v in header.items()):
            raise ValueError(f"{folder} holds a different colony: {started[0]}")
        if not started:
            record.append({"kind": "colony_start", **header, "schedule": [[asdict(s) for s in r] for r in schedule]})
        if n:
            _divided(record, division, parts, folder)
        if not record.of("colony_end"):
            _run_rounds(task, org, world, agent, schedule, budget, record, folder, work, parts,
                        f"{task.name}/{org.name}/{world_name}", log)
            if not record.of("selection"):
                chosen = org.select(record.public())
                if chosen is not None and chosen not in {s["id"] for s in record.of("submission")}:
                    raise ValueError(f"{org.name} selected {chosen!r}, which is not a submission")
                if org.retests and chosen is not None:          # the owner gets it loaded with all the measurements
                    chosen = Lab(task, world, org, record, folder).adopt(chosen)
                record.append({"kind": "selection", "id": chosen})
            record.append({"kind": "colony_end", **scoring.scores(record.events)})
        return record.of("colony_end")[0]
    finally:
        record.close()


def _divided(record, seed, parts, folder):
    """Record the division of the map once, without the parts' briefs; a resumed colony must divide it the same way."""
    public = [dict({k: v for k, v in p.items() if k != "brief"}, index=i) for i, p in enumerate(parts)]
    recorded = record.of("division")
    if not recorded:
        record.append({"kind": "division", "seed": seed, "parts": public})
    elif (recorded[0]["seed"], recorded[0]["parts"]) != (seed, public):
        raise ValueError(f"{folder} holds another division of the map than seed {seed} gives now")


def _run_rounds(task, org, world, agent, schedule, budget, record, folder, work, parts, label, log):
    """Every round not yet finished: its sessions side by side, the lab's re-test, then the organization's hook."""
    lab = Lab(task, world, org, record, folder)
    server, url = serve(lab)
    try:
        for r, specs in enumerate(schedule):
            if any(e["round"] == r for e in record.of("round_end")):
                continue
            specs = _assigned(org, specs, r, record, len(parts) if parts else 0)
            ended = {e["agent"] for e in record.of("session_end")}
            todo = [s for s in specs if s.name not in ended]
            pool = ThreadPoolExecutor(max(1, len(todo)))
            try:
                futures = [pool.submit(_session, task, world, org, agent, lab, url, record, spec, r, budget, folder, work,
                                       sum(len(specs) for specs in schedule) == 1, parts) for spec in todo]
                for f in futures:
                    e = f.result()
                    log(f"{label} {e['agent']} (round {e['round']}): exit {e['exit']}, {e['seconds']} s, "
                        f"{e['attempts']} attempt(s), cost {e['cost_usd']}")
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
            if org.retests:
                t0 = time.time()
                e = lab.retest(r)
                log(f"{label} retest (round {r}): {e['programs']} programs on {e['measurements']} measurements, "
                    f"{time.time() - t0:.1f} s")
            if r < len(schedule) - 1 and not any(e["round"] == r for e in record.of("hook")):
                for data in org.between_rounds(r, len(schedule), record.public()):
                    record.append({**data, "kind": "hook", "round": r})
            record.append({"kind": "round_end", "round": r})
    finally:
        server.shutdown()
        server.server_close()


def _assigned(org, specs, r, record, divided=0):
    """The specs round r runs: those its "assignment" event recorded (a resumed colony runs the same
    assignment), or else the organization's `assign`, recorded when it changed anything. `divided`: into how
    many parts the map is divided; then every agent's group must be its part, from 0 to divided - 1."""
    recorded = [e for e in record.of("assignment") if e["round"] == r]
    if recorded:
        return [AgentSpec(**s) for s in recorded[0]["specs"]]
    result = org.assign(list(specs), record.public())
    if (not isinstance(result, list) or not all(isinstance(s, AgentSpec) for s in result)
            or [(s.index, s.units) for s in result] != [(s.index, s.units) for s in specs]):
        raise ValueError(f"{org.name} assigned round {r} {result!r}: it must return the round's AgentSpecs, "
                         "with the same indexes and units in the same order")
    if divided and not all(isinstance(s.group, int) and 0 <= s.group < divided for s in result):
        raise ValueError(f"{org.name} assigned round {r} the groups {[s.group for s in result]}: the map is divided into "
                         f"{divided} parts, so every agent's group must be its part, a whole number from 0 to {divided - 1}")
    if result != specs:
        record.append({"kind": "assignment", "round": r, "specs": [asdict(s) for s in result]})
    return result


def _session(task, world, org, agent, lab, url, record, spec, r, budget, folder, work, alone, parts):
    """Prepare the agent's folder, run the session, and record its start and end. `alone`: the only agent of the colony.
    `parts`: the division of the map, or None."""
    limits = task.limits.scaled(spec.units)
    context = task.agent_context(world, spec.index, spec.units == budget.sessions)
    if parts is not None:
        context = dict(context, part=spec.group, division=parts)
    where = os.path.join(work, spec.name)
    shutil.rmtree(where, ignore_errors=True)
    os.makedirs(where)
    for name, text in task.starting_files(world).items():
        with open(os.path.join(where, name), "w") as f:
            f.write(text)
    shutil.copy(LAB_TOOL, os.path.join(where, "lab.py"))
    commands = ["submit", "board", "fetch", "handover", "status"]
    if org.verifier:
        commands.append("verify")
    if limits.experiments:
        commands += ["experiment", "data"]
    if org.waits(spec):
        commands.append("wait")
    with open(os.path.join(where, ".lab"), "w") as f:
        json.dump({"url": url, "token": lab.admit(spec, limits, context), "commands": commands, "cases": task.cases}, f)
    text = brief.compose(task, world, org, spec, limits, context, alone)
    resumed = any(e["agent"] == spec.name for e in record.of("session_start"))
    record.append({"kind": "session_start", "agent": spec.name, "round": r, "units": spec.units, "group": spec.group,
                   "role": spec.role, "limits": asdict(limits), "resumed": resumed})
    result = agents.run_session(agent, where, text, limits, lambda: lab.touched(spec.name))
    os.makedirs(os.path.join(folder, "sessions"), exist_ok=True)
    with open(os.path.join(folder, "sessions", f"{spec.name}.json"), "w") as f:
        json.dump(dict(result, brief=text, folder=where), f, indent=1)
    report = result.get("report") or {}
    return record.append({"kind": "session_end", "agent": spec.name, "round": r, "exit": result["exit"],
                          "timed_out": result["timed_out"], "seconds": result["seconds"], "attempts": result["attempts"],
                          "cost_usd": report.get("total_cost_usd"), "turns": report.get("num_turns"),
                          "is_error": report.get("is_error"), "denials": len(report.get("permission_denials") or []),
                          "models": sorted(report.get("modelUsage") or {})})
