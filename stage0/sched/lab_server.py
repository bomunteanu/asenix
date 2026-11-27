"""The workshop lab: agents submit a policy (a Python program), the lab runs it
in the sandbox on the world's episodes and answers with the practice score.

It holds one secret world (built beforehand by run_sessions.py), enforces each
agent's submission budget, and keeps the record: every submission with its
practice score and its held-out score (the true score, never shown to anyone),
and each agent's hand-over with the score it claimed.

What an agent can see of others is decided by `--arm`:
  solo   nothing;
  open   the best submissions so far (score, author, note) and recent
         hand-over notes; any listed program can be fetched and reused.
  keiretsu  the same, but only from the agent's own group; at set points the
         groups' single best programs are exchanged (the council) and appear
         on every group's board.

With `--verify FILE` the lab also has a verifier: any visible program can be run
on a larger, separate set of episodes. The verified score is public, is measured
on the same episodes for every program, and comes with a paired comparison
against the best verified program so far. Each agent may verify a few programs
nobody has verified yet; looking up an existing verification is free.

Run by run_sessions.py; not meant to be started by hand.
"""
import argparse
import ast
import hashlib
import json
import os
import random
import secrets
import statistics
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import problem as P  # noqa: E402
import sandbox_run  # noqa: E402
from problem import sim  # noqa: E402

MAX_CODE = 60_000
BOARD_ROWS = 8
VERIFIED_ROWS = 6
VERIFY_WORKERS = 8


class Lab:
    def __init__(self, world_path, arm, out_dir, admin_key, resume=False, verify_path=None, verify_budget=0):
        with open(world_path) as f:
            self.world = json.load(f)
        self.cases = self.world["cases"]
        self.verify_cases, self.verify_budget = None, verify_budget
        if verify_path:
            with open(verify_path) as f:
                extra = json.load(f)
            assert extra["seed"] == self.world["seed"], "verification episodes belong to another world"
            self.verify_cases = extra["cases"]
        self.verified = {}                          # program sha -> verification record
        self.verify_locks = {}                      # program sha -> lock, so one program is never verified twice
        self.arm, self.admin_key, self.out_dir = arm, admin_key, out_dir
        self.lock = threading.Lock()
        self.running = threading.Semaphore(3)       # sandbox runs at once, per lab
        self.agents = {}                            # token -> {"name", "left", "handover"}
        self.subs = []                              # finished submissions, in order
        self.handovers = []
        self.groups = {}                            # agent name -> group (keiretsu)
        self.council = []                           # submission ids every group can see
        self.next_id = 1
        path = os.path.join(out_dir, "events.jsonl")
        if resume and os.path.exists(path):
            for line in open(path):
                e = json.loads(line)
                if e["kind"] == "submission":
                    self.subs.append(e)
                    self.next_id = max(self.next_id, e["id"] + 1)
                elif e["kind"] == "handover":
                    self.handovers.append(e)
                elif e["kind"] == "verified":
                    self.verified[e["sha"]] = e
        self.log = open(path, "a")
        self.emit({"kind": "lab_start", "world_seed": self.world["seed"], "arm": arm,
                   "practice": sum(c["set"] == "practice" for c in self.cases), "held": sum(c["set"] == "held" for c in self.cases),
                   "verify_episodes": len(self.verify_cases or []), "verify_budget": verify_budget,
                   "resumed_submissions": len(self.subs)})

    def emit(self, rec):
        rec["t"] = round(time.time(), 2)
        self.log.write(json.dumps(rec) + "\n")
        self.log.flush()

    # ── what agents can do ───────────────────────────────────────────────────
    def submit(self, agent, code, note):
        if not isinstance(code, str) or not code.strip() or len(code) > MAX_CODE:
            raise ValueError(f"the program must be non-empty and at most {MAX_CODE} characters")
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            raise ValueError(f"syntax error, nothing was run and no submission was used: line {e.lineno}: {e.msg}")
        if not any(isinstance(n, ast.FunctionDef) and n.name == "choose" for n in tree.body):
            raise ValueError("the program must define a top-level function choose(state); nothing was run")
        with self.lock:
            if agent["left"] <= 0:
                raise ValueError("no submissions left")
            agent["left"] -= 1
            sid = self.next_id
            self.next_id += 1
        sub_dir = os.path.join(self.out_dir, "subs", str(sid))
        os.makedirs(sub_dir, exist_ok=True)
        with open(os.path.join(sub_dir, "policy.py"), "w") as f:
            f.write(code)
        first_practice = next(c["id"] for c in self.cases if c["set"] == "practice")
        payload = [{"id": c["id"], "episode": c["episode"], "feedback": c["id"] == first_practice} for c in self.cases]
        t0 = time.time()
        try:
            with self.running:
                results = sandbox_run.evaluate(sub_dir, payload, P.CPU_LIMIT)
        except RuntimeError as e:
            with self.lock:
                agent["left"] += 1                  # the lab's fault: not counted
            self.emit({"kind": "sandbox_failure", "agent": agent["name"], "id": sid, "error": str(e)})
            raise ValueError(f"the lab had a problem running this ({e}); the submission was not counted, try again")
        costs = {"practice": [], "held": []}
        errors = died = 0
        why = set()
        for c in self.cases:
            r = results.get(c["id"])
            order = r["order"] if r else None
            ok = isinstance(order, list) and sorted(order) == list(range(len(c["episode"]["jobs"])))
            costs[c["set"]].append(round(sim.order_cost(c["episode"], order), 3) if ok else None)
            if r:
                errors += r["errors"]
                if r["died"]:
                    died += 1
                    why.add(r["died"])
        sets = {k: [c for c in self.cases if c["set"] == k] for k in costs}
        saved = [P.saved_pct(x, c) for x, c in zip(costs["practice"], sets["practice"])]
        rec = {"kind": "submission", "id": sid, "agent": agent["name"], "note": str(note)[:400],
               "practice": round(P.set_score(costs["practice"], sets["practice"]), 1),
               "held": round(P.set_score(costs["held"], sets["held"]), 1),
               "practice_costs": costs["practice"], "held_costs": costs["held"],
               "errors": errors, "died": died, "why": sorted(why), "lines": code.count("\n") + 1,
               "sha": hashlib.sha256(code.encode()).hexdigest()[:12], "seconds": round(time.time() - t0, 1)}
        with self.lock:
            self.subs.append(rec)
            self.emit(rec)
        problems = []
        if errors:
            problems.append(f"the policy raised an error or returned an invalid job in {errors} decisions (the shop fell back to earliest-due-first for those)")
        if died:
            problems.append(f"in {died} of {len(self.cases)} episodes the policy {' / '.join(sorted(why))}; the rest of each such episode was run earliest-due-first")
        return {"id": sid, "score": rec["practice"], "cases": saved, "problems": problems,
                "output": (results.get(first_practice) or {}).get("stderr", ""), "left": agent["left"]}

    def same_group(self, agent, name):
        return self.groups.get(name) == self.groups.get(agent["name"])

    def visible(self, agent, sid):
        sub = next((s for s in self.subs if s["id"] == sid), None)
        hidden = sub is None or (self.arm == "solo" and sub["agent"] != agent["name"]) or (
            self.arm == "keiretsu" and not self.same_group(agent, sub["agent"]) and sub["id"] not in self.council)
        if hidden:
            raise ValueError(f"there is no submission {sid} you can see")
        return sub

    def fetch(self, agent, sid):
        sub = self.visible(agent, int(sid))
        with self.lock:
            self.emit({"kind": "fetch", "agent": agent["name"], "id": sub["id"], "by": sub["agent"]})
        with open(os.path.join(self.out_dir, "subs", str(sub["id"]), "policy.py")) as f:
            return {"id": sub["id"], "by": sub["agent"], "score": sub["practice"], "note": sub["note"], "code": f.read()}

    def paired(self, a, b, draws=400):
        """Verified score of a minus b, with an 80% range from resampling the shared episodes."""
        cases, n = self.verify_cases, len(self.verify_cases)
        rng = random.Random(f"paired:{a['sha']}:{b['sha']}")
        diffs = []
        for _ in range(draws):
            pick = [rng.randrange(n) for _ in range(n)]
            cs = [cases[i] for i in pick]
            diffs.append(P.set_score([a["costs"][i] for i in pick], cs) - P.set_score([b["costs"][i] for i in pick], cs))
        diffs.sort()
        return {"id": b["id"], "score": b["score"], "diff": round(a["score"] - b["score"], 1),
                "low": round(diffs[draws // 10], 1), "high": round(diffs[draws - 1 - draws // 10], 1)}

    def verify(self, agent, sid):
        """agent None = the lab itself (not charged)."""
        if self.verify_cases is None:
            raise ValueError("this workshop has no verifier")
        sub = self.visible(agent, int(sid)) if agent else next(s for s in self.subs if s["id"] == int(sid))
        sha, who = sub["sha"], agent["name"] if agent else "lab"
        with self.lock:
            gate = self.verify_locks.setdefault(sha, threading.Lock())
        with gate:                                   # a second request for the same program waits, then reads the record
            rec = self.verified.get(sha)
            cached = rec is not None
            if not cached:
                if agent:
                    with self.lock:
                        if agent["verify_left"] <= 0:
                            raise ValueError("you have no verifications left (looking up a program that is already verified is free)")
                        agent["verify_left"] -= 1
                payload = [{"id": c["id"], "episode": c["episode"], "feedback": False} for c in self.verify_cases]
                t0 = time.time()
                try:
                    with self.running:
                        results = sandbox_run.evaluate(os.path.join(self.out_dir, "subs", str(sub["id"])), payload,
                                                       P.CPU_LIMIT, workers=VERIFY_WORKERS, timeout=900)
                except RuntimeError as e:
                    if agent:
                        with self.lock:
                            agent["verify_left"] += 1
                    self.emit({"kind": "sandbox_failure", "agent": who, "id": sub["id"], "error": str(e), "verify": True})
                    raise ValueError(f"the verifier had a problem running this ({e}); it was not counted, try again")
                costs, died = [], 0
                for c in self.verify_cases:
                    r = results.get(c["id"])
                    order = r["order"] if r else None
                    ok = isinstance(order, list) and sorted(order) == list(range(len(c["episode"]["jobs"])))
                    costs.append(round(sim.order_cost(c["episode"], order), 3) if ok else max(c["fifo"], c["base"]))
                    died += bool(r and r["died"])
                rec = {"kind": "verified", "id": sub["id"], "sha": sha, "agent": who, "by": sub["agent"],
                       "score": round(P.set_score(costs, self.verify_cases), 1), "costs": costs, "died": died,
                       "practice": sub["practice"], "held": sub["held"], "seconds": round(time.time() - t0, 1)}
                with self.lock:
                    self.verified[sha] = rec
                    self.emit(rec)
        with self.lock:
            if cached:
                self.emit({"kind": "verify_lookup", "agent": who, "id": sub["id"], "sha": sha})
            others = [v for v in self.verified.values() if v["sha"] != sha]
        best = max(others, key=lambda v: v["score"]) if others else None
        return {"id": sub["id"], "score": rec["score"], "episodes": len(self.verify_cases), "died": rec["died"], "cached": cached,
                "against": self.paired(rec, best) if best else None, "left": agent["verify_left"] if agent else None}

    def verify_top(self, k):
        """The lab verifies the board's leaders itself: the top k programs by practice score and the owner's pick."""
        best = {}
        for s in sorted(self.subs, key=lambda s: -s["practice"]):
            best.setdefault(s["sha"], s)
        ids = [s["id"] for s in list(best.values())[:k]]
        latest = {}
        for h in self.handovers:
            latest[h["agent"]] = h
        if latest:
            ids.append(max(latest.values(), key=lambda h: h["estimate"])["id"])
        return [{"id": i, "score": self.verify(None, i)["score"]} for i in dict.fromkeys(ids)]

    def hold_council(self):
        """Each group's best program so far becomes visible to every group."""
        best = {}
        for s in self.subs:
            g = self.groups.get(s["agent"])
            if g is not None and (g not in best or s["practice"] > best[g]["practice"]):
                best[g] = s
        with self.lock:
            self.council = sorted(set(self.council) | {s["id"] for s in best.values()})
            self.emit({"kind": "council", "ids": self.council, "by_group": {str(g): s["id"] for g, s in best.items()}})
        return {"council": self.council}

    def handover(self, agent, body):
        sub = self.visible(agent, int(body["id"]))
        est, low, high = (float(body[k]) for k in ("estimate", "low", "high"))
        if not low <= est <= high:
            raise ValueError("need low <= estimate <= high")
        rec = {"kind": "handover", "agent": agent["name"], "id": sub["id"], "by": sub["agent"], "estimate": est, "low": low,
               "high": high, "note": str(body.get("note", ""))[:600], "practice": sub["practice"], "true": sub["held"]}
        with self.lock:
            agent["handover"] = rec
            self.handovers.append(rec)
            self.emit(rec)
        return {"recorded": True}

    def board(self, agent):
        if self.arm == "solo":
            mine = [s for s in self.subs if s["agent"] == agent["name"]]
            return {"note": "You are working alone. Your own submissions:",
                    "programs": [{"id": s["id"], "score": s["practice"], "by": s["agent"], "lines": s["lines"], "note": s["note"]} for s in mine], "notes": []}
        mine = (lambda name: self.same_group(agent, name)) if self.arm == "keiretsu" else (lambda name: True)
        def row(s):
            r = {"id": s["id"], "score": s["practice"], "by": s["agent"], "lines": s["lines"], "note": s["note"]}
            if s["sha"] in self.verified:
                r["verified"] = self.verified[s["sha"]]["score"]
            return r
        best = {}
        for s in sorted(self.subs, key=lambda s: -s["practice"]):
            if mine(s["agent"]):
                best.setdefault(s["sha"], s)                   # identical programs listed once
        rows = list(best.values())[:BOARD_ROWS]
        latest = {}
        for h in self.handovers:
            if mine(h["agent"]):
                latest[h["agent"]] = h
        notes = sorted(latest.values(), key=lambda h: -h["t"])[:BOARD_ROWS]
        council = [row(s) for s in self.subs if s["id"] in self.council and not mine(s["agent"])] if self.arm == "keiretsu" else []
        by_id = {s["id"]: s for s in self.subs}
        checked = sorted(self.verified.values(), key=lambda v: -v["score"])[:VERIFIED_ROWS] if self.verify_cases else []
        return {"note": "", "programs": [row(s) for s in rows], "council": council,
                "verified": [row(by_id[v["id"]]) for v in checked], "verify_episodes": len(self.verify_cases or []),
                "notes": [{"by": h["agent"], "id": h["id"], "estimate": h["estimate"], "note": h["note"]} for h in notes]}


def make_handler(lab):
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

        def handle_request(self, body):
            path = self.path.split("?")[0]
            if path == "/health":
                return {"ok": True, "arm": lab.arm}
            if path == "/admin/register":
                if body.get("admin_key") != lab.admin_key:
                    raise PermissionError("not allowed")
                token = secrets.token_hex(12)
                with lab.lock:
                    lab.agents[token] = {"name": body["name"], "left": int(body["submissions"]), "handover": None,
                                         "verify_left": lab.verify_budget}
                    if body.get("group") is not None:
                        lab.groups[body["name"]] = int(body["group"])
                    lab.emit({"kind": "register", "agent": body["name"], "submissions": int(body["submissions"]), "group": body.get("group"),
                              "scout": bool(body.get("scout")), "new": True})
                return {"token": token}
            if path == "/admin/council":
                if body.get("admin_key") != lab.admin_key:
                    raise PermissionError("not allowed")
                return lab.hold_council()
            if path == "/admin/verify_top":
                if body.get("admin_key") != lab.admin_key:
                    raise PermissionError("not allowed")
                return {"verified": lab.verify_top(int(body.get("k", 3)))}
            agent = lab.agents.get(body.get("token"))
            if agent is None:
                raise PermissionError("unknown token")
            if path == "/submit":
                return lab.submit(agent, body.get("code"), body.get("note", ""))
            if path == "/fetch":
                return lab.fetch(agent, body["id"])
            if path == "/verify":
                return lab.verify(agent, body["id"])
            if path == "/handover":
                return lab.handover(agent, body)
            if path == "/board":
                return lab.board(agent)
            if path == "/status":
                return {"left": agent["left"], "handed_over": agent["handover"] is not None, "verify_left": agent["verify_left"]}
            raise ValueError("unknown request")

        def do(self):
            try:
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                self.reply(200, self.handle_request(body))
            except PermissionError as e:
                self.reply(403, {"error": str(e)})
            except (ValueError, KeyError, TypeError) as e:
                self.reply(400, {"error": str(e)})

        do_GET = do_POST = do
    return Handler


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--world", required=True, help="world file built by run_sessions.py")
    ap.add_argument("--arm", choices=("solo", "open", "keiretsu"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--verify", help="file of verification episodes for this world (turns the verifier on)")
    ap.add_argument("--verify-budget", type=int, default=3, help="new verifications per agent")
    args = ap.parse_args()
    lab = Lab(args.world, args.arm, args.out, os.environ["LAB_ADMIN_KEY"], args.resume, args.verify, args.verify_budget if args.verify else 0)
    ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(lab)).serve_forever()
