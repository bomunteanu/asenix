"""The lab: the only thing an agent can talk to.

It holds one secret world and the colony's record. Agents reach it over HTTP
on 127.0.0.1 through `lab.py` in their folder; the runner calls `admit` and
`touched` directly. The lab enforces every budget itself, has every program
scored by the task (in the sandbox), and writes every event to the record.
What an agent may see is decided by the organization (`can_see`, `lists`, `rank`, `front_page`).

What it keeps from the prototype, on purpose:
- a program with a syntax error or no entry function is refused before anything is charged;
- a sandbox failure is the lab's fault, so the submission is refunded;
- every submission is also scored on the held-out set; that score goes into the record's
  secret part and is never shown to anyone;
- identical programs are listed once on the board;
- the verifier scores a program once, however many agents ask and however concurrently,
  and compares it with the best verified program, with an 80% range from resampling.

Measurements (experiments) are record entries like any other: an agent sees
those the organization lets it see, as data.json. A submitted program gets a
snapshot of its author's data.json beside it, which it may read when it runs;
every later run of that program (held-out, verifier) uses the same snapshot.
A program's identity (its sha) covers its code and its snapshot together; its
code_sha covers its code alone. An experiment line the task refuses is recorded
as a "refused" event, and a lab failure there as a "sandbox_failure".

For an organization that re-tests (`Organization.retests`), the runner has the lab
score every different program again after every round, with all the colony's
measurements (the pool) as its data (`retest`); the board shows each program at
its latest re-test, and the program selected in the end is handed to the owner
loaded with the pool, as a submission of the lab's own (`adopt`).
"""
import hashlib
import json
import math
import os
import random
import shutil
import tempfile
import threading
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .sandbox import SandboxError

MAX_CODE = 60_000             # characters in one program
VERIFIED_ROWS = 6
SANDBOX_RUNS = 3              # evaluations running at once, per lab
WAIT_SECONDS = 90             # how long one `wait` holds at most


@dataclass
class Agent:
    spec: object                  # its AgentSpec
    limits: object                # its Limits, already scaled to its units
    context: dict                 # what the task gave it privately (Task.agent_context)


class Lab:
    def __init__(self, task, world, org, record, folder):
        self.task, self.world, self.org, self.record, self.folder = task, world, org, record, folder
        self.lock = threading.Lock()
        self.running = threading.Semaphore(SANDBOX_RUNS)
        self.agents = {}              # token -> Agent
        self.pending = Counter()      # (agent name, allowance) -> charges not yet in the record
        self.verify_gates = {}        # program sha -> lock, so one program is never verified twice
        self.first_waits = {}         # agent name -> when it first asked to wait (used if its session has no start)
        self.next_id = max((s["id"] for s in record.of("submission")), default=0) + 1

    # ── for the runner ───────────────────────────────────────────────────────
    def admit(self, spec, limits, context):
        """Let an agent in for one session; returns the token its lab.py presents."""
        token = os.urandom(12).hex()
        with self.lock:
            self.agents[token] = Agent(spec, limits, context)
        return token

    def touched(self, name):
        """Has this agent submitted or handed over anything (including anything still being scored)?"""
        with self.lock:
            if self.pending[(name, "submissions")]:
                return True
        return any(e["agent"] == name for kind in ("submission", "handover") for e in self.record.of(kind))

    def pool(self):
        """Every measurement of the colony, oldest first, as data.json shares it, with who took it ("by") and its
        number in the colony's record ("n")."""
        return [dict(e["result"]["data"], by=e["agent"], n=n) for n, e in enumerate(self.record.of("experiment"), 1)]

    def retest(self, rnd):
        """Score every different program of the colony again, the way a submission is scored but with the pool as its
        data, after the sessions of round `rnd` have ended: one "retest" event per program text (the earliest
        submission with that text stands for all of them), then one "retested" event, which it returns. A program
        already re-tested in this round is not run again, and a round already re-tested is skipped. A program whose
        run fails twice by the lab's fault is left without a re-test for this round."""
        if not self.task.limits.experiments:
            raise ValueError(f"{self.task.name} has no experiments: there are no measurements to re-test programs on")
        done = [e for e in self.record.of("retested") if e["round"] == rnd]
        if done:
            return done[0]
        pool = self.pool()
        texts = {}                                               # program text -> ids of its submissions, lowest first
        for s in sorted(self.record.of("submission"), key=lambda s: s["id"]):    # the record is in order of scoring, not of id
            if "adopted" not in s:
                texts.setdefault(self._code(s["id"]), []).append(s["id"])
        tested = {e["id"] for e in self.record.of("retest") if e["round"] == rnd}
        todo = [ids for ids in texts.values() if ids[0] not in tested]
        with ThreadPoolExecutor(SANDBOX_RUNS) as threads:
            list(threads.map(lambda ids: self._retest_one(rnd, ids, pool), todo))
        programs = sum(e["round"] == rnd for e in self.record.of("retest"))
        return self.record.append({"kind": "retested", "round": rnd, "programs": programs, "measurements": len(pool)})

    def adopt(self, sid):
        """The program handed to the owner: submission `sid` loaded with the pool, made a submission of its own by
        "lab" and scored like any other. Returns its id. A copy of `sid` already made on as many measurements is
        returned as it is. A lab failure is tried again up to three times, then raised."""
        pool = self.pool()
        made = [s for s in self.record.of("submission") if s.get("adopted") == sid and s.get("measurements") == len(pool)]
        if made:
            return made[0]["id"]
        author = next(s["agent"] for s in self.record.of("submission") if s["id"] == sid)
        code, snapshot = self._code(sid), json.dumps(pool)
        with self.lock:
            new = self.next_id
            self.next_id += 1
        folder = self.program_folder(new)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, self.task.program_file), "w") as f:
            f.write(code)
        with open(os.path.join(folder, "data.json"), "w") as f:
            f.write(snapshot)
        t0 = time.time()
        for attempt in range(4):
            try:
                with self.running:
                    practice = self.task.evaluate(self.world, folder, "practice")
                    held = self.task.evaluate(self.world, folder, "held")
                break
            except SandboxError as e:
                self.record.append({"kind": "sandbox_failure", "agent": "lab", "id": new, "error": str(e), "adopt": sid})
                if attempt == 3:
                    raise
        rec = {"kind": "submission", "id": new, "agent": "lab", "group": None,
               "note": f"program {sid} by {author}, loaded with all {len(pool)} measurements", "practice": practice.score,
               "sha": hashlib.sha256((code + snapshot).encode()).hexdigest()[:12], "lines": code.count("\n") + 1,
               "seconds": round(time.time() - t0, 1), "log": practice.log, "secret": {"held": held.score, "log": held.log},
               "code_sha": hashlib.sha256(code.encode()).hexdigest()[:12], "measurements": len(pool), "adopted": sid}
        rec["tag"] = self.task.tag(dict(rec, code=code))
        return self.record.append(rec)["id"]

    # ── for agents ───────────────────────────────────────────────────────────
    def submit(self, agent, code, note):
        if not isinstance(code, str) or not code.strip() or len(code) > MAX_CODE:
            raise ValueError(f"the program must be non-empty and at most {MAX_CODE} characters")
        self.task.check(code)
        name = agent.spec.name
        with self.lock:
            self._charge(agent, "submissions")
            sid = self.next_id
            self.next_id += 1
        folder = self.program_folder(sid)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, self.task.program_file), "w") as f:
            f.write(code)
        data = self.data(agent) if self.task.limits.experiments else None
        snapshot = "" if data is None else json.dumps(data)
        if snapshot:
            with open(os.path.join(folder, "data.json"), "w") as f:
                f.write(snapshot)
        t0 = time.time()
        try:
            with self.running:
                practice = self.task.evaluate(self.world, folder, "practice")
                held = self.task.evaluate(self.world, folder, "held")
        except Exception as e:
            self._refund(agent, "submissions")                    # the lab's fault: not counted
            if not isinstance(e, SandboxError):
                raise
            self.record.append({"kind": "sandbox_failure", "agent": name, "id": sid, "error": str(e)})
            raise ValueError(f"the lab had a problem running this ({e}); the submission was not counted, try again")
        rec = {"kind": "submission", "id": sid, "agent": name, "group": agent.spec.group, "note": str(note)[:400],
               "practice": practice.score, "sha": hashlib.sha256((code + snapshot).encode()).hexdigest()[:12],
               "lines": code.count("\n") + 1, "seconds": round(time.time() - t0, 1), "log": practice.log,
               "secret": {"held": held.score, "log": held.log}}
        rec["code_sha"] = hashlib.sha256(code.encode()).hexdigest()[:12]
        if data is not None:
            rec["measurements"] = len(data)
        rec["tag"] = self.task.tag(dict(rec, code=code))
        self._settle(agent, "submissions", rec)
        return {"id": sid, "score": practice.score, "feedback": practice.feedback, "left": self._left(agent, "submissions")}

    def fetch(self, agent, sid):
        sub = self._visible(agent, sid)
        if self.org.retests:
            sub = self._current(sub, self.record.public())
        self.record.append({"kind": "fetch", "agent": agent.spec.name, "id": sub["id"], "by": sub["agent"]})
        with open(os.path.join(self.program_folder(sub["id"]), self.task.program_file)) as f:
            code = f.read()
        return {"id": sub["id"], "by": sub["agent"], "score": sub["practice"], "note": sub["note"], "code": code,
                "file": f"sub_{sub['id']}{os.path.splitext(self.task.program_file)[1]}"}

    def board(self, agent):
        history = self.record.public()
        subs = [e for e in history if e["kind"] == "submission" and self.org.lists(agent.spec, e, history)]
        if self.org.retests:                                     # each program at its latest re-test
            subs = [self._current(e, history) for e in subs]
        ranked = self.org.rank(subs, history)
        once = "code_sha" if self.org.retests else "sha"        # a re-test scores a text, whatever data came with it
        best = {}                                                # identical programs listed once, unless the organization lists every run
        for e in ranked:
            best.setdefault(e[once], e)
        listed = list(best.values()) if self.org.board_once else ranked
        verified = {e["sha"]: e["score"] for e in history if e["kind"] == "verified"}

        def row(e):
            r = {"id": e["id"], "score": e["practice"], "by": e["agent"], "lines": e["lines"], "note": e["note"]}
            if e["sha"] in verified:
                r["verified"] = verified[e["sha"]]
            if "checked_on" in e:
                r["checked_on"] = e["checked_on"]
            return r
        latest = {}
        for e in history:
            if e["kind"] == "handover" and self.org.lists(agent.spec, e, history):
                latest[e["agent"]] = e
        notes = sorted(latest.values(), key=lambda h: -h["t"])[:self.org.note_rows]
        out = {"programs": [row(e) for e in listed[:self.org.board_rows]],
               "notes": [{"by": h["agent"], "id": h["id"], "estimate": h["estimate"], "note": h["note"]} for h in notes]}
        if self.org.board_title:
            out["title"] = self.org.board_title
        page = self.org.front_page(agent.spec, history)
        if page:
            out["page"] = page
        if self.org.verifier:
            checked = sorted((s for s in best if s in verified), key=lambda s: -verified[s])[:VERIFIED_ROWS]
            out["verified"] = [row(best[s]) for s in checked]
            out["verify_cases"] = len(self.world["sets"]["verify"])
        if self.task.limits.experiments:
            counts = Counter(e["tag"] for e in history
                             if e["kind"] == "experiment" and e["tag"] and self.org.can_see(agent.spec, e, history))
            labels = list(self.task.labels(self.world)) + sorted(set(counts) - set(self.task.labels(self.world)))
            out["measurements"] = [[label, counts[label]] for label in labels]
        return out

    def verify(self, agent, sid):
        if not self.org.verifier:
            raise ValueError("there is no verifier here")
        sub = self._visible(agent, sid)
        sha, name, cost = sub["sha"], agent.spec.name, agent.limits.verify_cost
        with self.lock:
            gate = self.verify_gates.setdefault(sha, threading.Lock())
        with gate:                                   # a second request for the same program waits, then reads the record
            rec = next((v for v in self.record.of("verified") if v["sha"] == sha), None)
            cached = rec is not None
            if cached:
                self.record.append({"kind": "verify_lookup", "agent": name, "id": sub["id"], "sha": sha})
            else:
                with self.lock:
                    self._charge(agent, "submissions", cost)
                t0 = time.time()
                try:
                    with self.running:
                        ev = self.task.evaluate(self.world, self.program_folder(sub["id"]), "verify")
                except Exception as e:
                    self._refund(agent, "submissions", cost)
                    if not isinstance(e, SandboxError):
                        raise
                    self.record.append({"kind": "sandbox_failure", "agent": name, "id": sub["id"], "error": str(e), "verify": True})
                    raise ValueError(f"the verifier had a problem running this ({e}); it was not counted, try again")
                rec = {"kind": "verified", "id": sub["id"], "sha": sha, "agent": name, "by": sub["agent"], "score": ev.score,
                       "cost": cost, "feedback": ev.feedback, "values": ev.values, "log": ev.log,
                       "seconds": round(time.time() - t0, 1)}
                rec = self._settle(agent, "submissions", rec, cost)
        others = [v for v in self.record.of("verified") if v["sha"] != sha]
        best = max(others, key=lambda v: v["score"]) if others else None
        return {"id": sub["id"], "score": rec["score"], "cases": len(rec["values"]), "feedback": rec["feedback"],
                "cached": cached, "against": self._paired(rec, best) if best else None,
                "left": self._left(agent, "submissions")}

    def experiments(self, agent, requests):
        """Run a list of experiments (each a list of words), one unit of the allowance each, and answer one line
        of result per experiment, in the order of the list. Up to the task's `experiments_at_once` run side by side:
        a line is charged when it starts, which is when fewer than that many are running and every line before it
        has started, and is settled (or refunded, if it was refused) in the order of the list. A refused line is
        not counted. With one at a time, each line is charged, run and settled before the next starts."""
        if not agent.limits.experiments:
            raise ValueError("there are no experiments here")
        if not isinstance(requests, list) or not all(isinstance(r, list) and all(isinstance(w, str) for w in r) for r in requests):
            raise ValueError("experiments are lines of words")
        programs, at_once = self._programs(agent), self.task.experiments_at_once
        waiting, out, failure = deque(), [], []     # waiting: lines not yet answered, in order: text, or (words, run)

        def answer_oldest():
            item = waiting.popleft()
            if isinstance(item, str):
                out.append(item)
                return
            words, run = item
            try:
                result = run.result()
            except Exception as e:
                self._refund(agent, "experiments")
                if not isinstance(e, (ValueError, SandboxError)):
                    failure.append(e)
                    return
                if isinstance(e, SandboxError):
                    self.record.append({"kind": "sandbox_failure", "agent": agent.spec.name, "experiment": words, "error": str(e)})
                else:
                    self.record.append({"kind": "refused", "agent": agent.spec.name, "group": agent.spec.group, "request": words,
                                        "error": str(e)})
                out.append(f"not run, not counted: {e}")
                return
            rec = {"kind": "experiment", "agent": agent.spec.name, "group": agent.spec.group, "request": words, "result": result}
            rec["tag"] = self.task.tag(rec)
            self._settle(agent, "experiments", rec)
            out.append(result["text"])

        with ThreadPoolExecutor(at_once) as pool:
            for words in requests:
                while sum(not isinstance(item, str) for item in waiting) >= at_once:
                    answer_oldest()
                if failure:                          # the lab itself failed: start nothing more
                    break
                try:
                    with self.lock:
                        self._charge(agent, "experiments")
                except ValueError as e:
                    waiting.append(f"not run: {e}")
                    continue
                waiting.append((words, pool.submit(self.task.experiment, self.world, agent.context, words, programs)))
            while waiting:
                answer_oldest()
        if failure:
            raise failure[0]
        return {"results": out, "left": self._left(agent, "experiments")}

    def data(self, agent):
        """Every measurement this agent holds, oldest first, as the task shares it, with who took it
        ("by") and its number in the colony's record ("n"). An agent holds the measurements the
        organization lets it see, and those stored with any program it submitted or fetched: a
        program comes with its data, so exchanging a program passes on what it was fitted to."""
        history = self.record.public()
        held, n = {}, 0
        for e in history:
            if e["kind"] == "experiment":
                n += 1
                if self.org.can_see(agent.spec, e, history):
                    held[n] = dict(e["result"]["data"], by=e["agent"], n=n)
        for p in self._programs(agent):
            path = os.path.join(self.program_folder(p["id"]), "data.json")
            if os.path.exists(path):
                with open(path) as f:
                    for m in json.load(f):
                        held.setdefault(m["n"], m)
        return [held[k] for k in sorted(held)]

    def handover(self, agent, body):
        sub = self._visible(agent, body["id"])
        est, low, high = (float(body[k]) for k in ("estimate", "low", "high"))
        if not all(math.isfinite(x) for x in (est, low, high)) or not low <= est <= high:
            raise ValueError("need finite numbers with low <= estimate <= high")
        self.record.append({"kind": "handover", "agent": agent.spec.name, "group": agent.spec.group, "id": sub["id"],
                            "by": sub["agent"], "estimate": est, "low": low, "high": high,
                            "note": str(body.get("note", ""))[:600], "practice": sub["practice"]})
        return {"recorded": True}

    def status(self, agent):
        out = {"left": self._left(agent, "submissions"),
               "handed_over": any(e["agent"] == agent.spec.name for e in self.record.of("handover"))}
        if self.org.verifier:
            out["verify_cost"] = agent.limits.verify_cost
        if agent.limits.experiments:
            out["experiments_left"] = self._left(agent, "experiments")
        return out

    def wait(self, agent):
        """Hold until a program this agent can see, submitted since its session started, scores higher in practice
        than every program it could see from before then and than the starting point (which scores 0 and is in
        every agent's folder), or WAIT_SECONDS have passed. The start is the agent's most recent "session_start"
        in the record, else its first call here."""
        if not self.org.waits(agent.spec):
            raise ValueError("this command is not available to you")
        name, t0 = agent.spec.name, time.time()
        with self.lock:
            first = self.first_waits.setdefault(name, t0)
        history = self.record.public()
        starts = [e["t"] for e in history if e["kind"] == "session_start" and e["agent"] == name]
        start = starts[-1] if starts else first
        before = max([0.0] + [e["practice"] for e in history if e["kind"] == "submission" and e["t"] < start
                              and self.org.can_see(agent.spec, e, history)])
        while True:                                  # no lock is held while sleeping
            history = self.record.public()
            better = [e for e in history if e["kind"] == "submission" and e["t"] >= start
                      and e["practice"] > before and self.org.can_see(agent.spec, e, history)]
            left = t0 + WAIT_SECONDS - time.time()
            if better or left <= 0:
                break
            time.sleep(min(0.5, left))
        best = max(better, key=lambda e: e["practice"]) if better else None
        seconds = round(time.time() - t0, 1)
        self.record.append({"kind": "wait", "agent": name, "seconds": seconds, "id": best["id"] if best else None})
        if best is None:
            return {"better": False, "seconds": seconds}
        return {"better": True, "id": best["id"], "score": best["practice"], "by": best["agent"], "seconds": seconds}

    # ── internals ────────────────────────────────────────────────────────────
    def program_folder(self, sid):
        return os.path.join(self.folder, "subs", str(sid))

    def _visible(self, agent, sid):
        """The public entry of a submission this agent may see, or ValueError."""
        sid = int(sid)
        history = self.record.public()
        sub = next((e for e in history if e["kind"] == "submission" and e["id"] == sid), None)
        if sub is None or not self.org.can_see(agent.spec, sub, history):
            raise ValueError(f"there is no submission {sid} you can see")
        return sub

    def _code(self, sid):
        """The program text of a submission."""
        with open(os.path.join(self.program_folder(sid), self.task.program_file)) as f:
            return f.read()

    def _current(self, sub, history):
        """A submission as a re-testing board shows it: "practice" is its latest re-test score, or its own before its
        first re-test, and "checked_on" how many measurements that score was made on."""
        tests = [e for e in history if e["kind"] == "retest" and sub["id"] in e["ids"]]
        if tests:
            return dict(sub, practice=tests[-1]["score"], checked_on=tests[-1]["measurements"])
        return dict(sub, checked_on=sub.get("measurements"))

    def _retest_one(self, rnd, ids, pool):
        """Re-test one program text (its submissions `ids`) on the pool, in a folder of its own; once more after a lab failure."""
        for _ in range(2):
            t0 = time.time()
            try:
                with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
                    shutil.copy(os.path.join(self.program_folder(ids[0]), self.task.program_file), tmp)
                    with open(os.path.join(tmp, "data.json"), "w") as f:
                        json.dump(pool, f)
                    with self.running:
                        practice = self.task.evaluate(self.world, tmp, "practice")
                        held = self.task.evaluate(self.world, tmp, "held")
            except SandboxError as e:
                self.record.append({"kind": "sandbox_failure", "agent": "lab", "id": ids[0], "error": str(e), "retest": rnd})
                continue
            self.record.append({"kind": "retest", "round": rnd, "id": ids[0], "ids": ids, "score": practice.score,
                                "measurements": len(pool), "log": practice.log, "seconds": round(time.time() - t0, 1),
                                "secret": {"held": held.score, "log": held.log}})
            return

    def _programs(self, agent):
        """The public entries of the programs this agent submitted or fetched and may still see."""
        history = self.record.public()
        name = agent.spec.name
        fetched = {e["id"] for e in history if e["kind"] == "fetch" and e["agent"] == name}
        return [e for e in history if e["kind"] == "submission" and (e["agent"] == name or e["id"] in fetched)
                and self.org.can_see(agent.spec, e, history)]

    def _used(self, agent, allowance):
        """How much of an allowance an agent has used: what is in the record plus what is in flight.
        A new verification uses `verify_cost` submissions."""
        name = agent.spec.name
        if allowance == "submissions":
            used = sum(e["agent"] == name for e in self.record.of("submission"))
            used += sum(e["cost"] for e in self.record.of("verified") if e["agent"] == name)
        else:
            used = sum(e["agent"] == name for e in self.record.of("experiment"))
        return used + self.pending[(name, allowance)]

    def _left(self, agent, allowance):
        with self.lock:
            return getattr(agent.limits, allowance) - self._used(agent, allowance)

    def _charge(self, agent, allowance, n=1):
        """Take n units of an allowance; call with self.lock held."""
        left = getattr(agent.limits, allowance) - self._used(agent, allowance)
        if left < n:
            raise ValueError(f"no {allowance} left" if left <= 0 else f"this needs {n} {allowance} and you have {left} left")
        self.pending[(agent.spec.name, allowance)] += n

    def _refund(self, agent, allowance, n=1):
        with self.lock:
            self.pending[(agent.spec.name, allowance)] -= n

    def _settle(self, agent, allowance, event, n=1):
        """Record the event that uses charged units, in the same step as releasing the charge."""
        with self.lock:
            event = self.record.append(event)
            self.pending[(agent.spec.name, allowance)] -= n
        return event

    def _paired(self, a, b, draws=400):
        """Verified score of a minus b, with an 80% range from resampling the shared cases."""
        n = len(a["values"])
        rng = random.Random(f"paired:{a['sha']}:{b['sha']}")
        diffs = []
        for _ in range(draws):
            picks = [rng.randrange(n) for _ in range(n)]
            diffs.append(self.task.rescore(self.world, "verify", a["values"], picks)
                         - self.task.rescore(self.world, "verify", b["values"], picks))
        diffs.sort()
        return {"id": b["id"], "score": b["score"], "diff": round(a["score"] - b["score"], 1),
                "low": round(diffs[draws // 10], 1), "high": round(diffs[draws - 1 - draws // 10], 1)}


def serve(lab):
    """Start the lab's HTTP server on a free port of 127.0.0.1, in a background thread. Returns (server, url)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(lab))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _handler(lab):
    routes = {"/submit": lambda a, b: lab.submit(a, b.get("code"), b.get("note", "")),
              "/board": lambda a, b: lab.board(a),
              "/fetch": lambda a, b: lab.fetch(a, b["id"]),
              "/verify": lambda a, b: lab.verify(a, b["id"]),
              "/experiment": lambda a, b: lab.experiments(a, b.get("requests")),
              "/data": lambda a, b: {"data": lab.data(a)},
              "/handover": lambda a, b: lab.handover(a, b),
              "/status": lambda a, b: lab.status(a),
              "/wait": lambda a, b: lab.wait(a)}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, obj):
            raw = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            try:
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n)) if n else {}
                route = routes.get(self.path.split("?")[0])
                if route is None:
                    raise ValueError("unknown request")
                agent = lab.agents.get(body.get("token"))
                if agent is None:
                    raise PermissionError("unknown token")
                self.reply(200, route(agent, body))
            except PermissionError as e:
                self.reply(403, {"error": str(e)})
            except (ValueError, KeyError, TypeError) as e:
                self.reply(400, {"error": str(e)})
            except Exception as e:                       # noqa: BLE001 - a fault of the lab, reported to the agent
                self.reply(500, {"error": f"the lab failed: {e!r}"})

    return Handler
