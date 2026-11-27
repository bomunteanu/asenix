"""The lab: a black-box problem that real agents test configurations against.

It holds one stage-0 world whose seed never leaves this process, answers each
test with a noisy score, enforces every agent's test budget, and keeps the
record: every test with its true score, every finding an agent wrote down with
the estimate it claimed, and each agent's final hand-over.

What an agent can see is decided by `--arm`:
  solo      nothing from anyone else;
  numbers   the 10 configurations with the best single measurements so far;
  rich      the 10 findings and hand-overs with the highest claimed estimates,
            with their intervals and notes;
  lines     everything tested, grouped into lines of work (configurations within
            8 dials of each other): the two best measurements of each line and
            how many researchers and tests went into it.

Run by run_sessions.py; not meant to be started by hand.
"""
import argparse
import json
import os
import random
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import world as W  # noqa: E402

MAX_PER_CALL = 5


class Lab:
    def __init__(self, family, world_seed, sigma, arm, out_dir, admin_key, resume=False):
        self.world = W.make_world(family, world_seed)
        self.sigma, self.arm, self.admin_key = sigma, arm, admin_key
        self.noise = random.Random(f"lab-noise:{world_seed}:{secrets.token_hex(8)}")
        self.lock = threading.Lock()
        self.agents = {}            # token -> {"name", "left", "tests", "findings", "handover"}
        self.tests = []             # every measurement, in order
        self.findings = []
        self.handovers = []
        path = os.path.join(out_dir, "events.jsonl")
        if resume:                  # carry on an earlier colony: its record goes back on the board
            for line in open(path):
                e = json.loads(line)
                if e["kind"] == "lab_start" and (e["world_seed"], e["sigma"]) != (world_seed, sigma):
                    sys.exit("resume: world seed or noise differ from the earlier run")
                {"test": self.tests, "finding": self.findings, "handover": self.handovers}.get(e["kind"], []).append(e)
        self.log = open(path, "a")
        self.emit({"kind": "lab_start", "family": family, "world_seed": world_seed, "sigma": sigma, "arm": arm,
                   "optimum": self.world.optimum, "median_random": self.world.median_random,
                   "optimum_config": "".join(map(str, self.world.optimum_config))})

    def emit(self, rec):
        rec["t"] = round(time.time(), 2)
        self.log.write(json.dumps(rec) + "\n")
        self.log.flush()

    @staticmethod
    def parse(text):
        text = str(text).strip()
        if len(text) != W.N_KNOBS or any(ch not in "0123" for ch in text):
            raise ValueError(f"a configuration is exactly {W.N_KNOBS} digits, each 0-3")
        return tuple(int(ch) for ch in text)

    def claim(self, body):
        """Validated (config, estimate, low, high, note) from a finding or hand-over."""
        cfg = self.parse(body.get("config"))
        est, low, high = (float(body[k]) for k in ("estimate", "low", "high"))
        if not low <= est <= high:
            raise ValueError("need low <= estimate <= high")
        return cfg, est, low, high, str(body.get("note", ""))[:400]

    # ── what agents can do ───────────────────────────────────────────────────
    def test(self, agent, configs):
        if not 1 <= len(configs) <= MAX_PER_CALL:
            raise ValueError(f"send 1 to {MAX_PER_CALL} configurations per call")
        cfgs = [self.parse(c) for c in configs]
        if len(cfgs) > agent["left"]:
            raise ValueError(f"only {agent['left']} tests left")
        out = []
        for cfg in cfgs:
            true = self.world.score(cfg)
            measured = round(true + self.noise.gauss(0.0, self.sigma), 1)
            agent["left"] -= 1
            agent["tests"] += 1
            text = "".join(map(str, cfg))
            rec = {"kind": "test", "agent": agent["name"], "n": agent["tests"], "config": text,
                   "true": true, "measured": measured, "basin": self.world.basin(cfg),
                   "dead_zone": self.world.in_dead_zone(cfg)}
            self.tests.append(rec)
            self.emit(rec)
            out.append({"config": text, "score": measured})
        return {"results": out, "tests_left": agent["left"]}

    def finding(self, agent, body, final=False):
        cfg, est, low, high, note = self.claim(body)
        text = "".join(map(str, cfg))
        own = [t["measured"] for t in self.tests if t["agent"] == agent["name"] and t["config"] == text]
        rec = {"kind": "handover" if final else "finding", "agent": agent["name"], "config": text,
               "estimate": est, "low": low, "high": high, "note": note,
               "true": self.world.score(cfg), "own_measurements": own}
        self.emit(rec)
        if final:
            agent["handover"] = rec
            self.handovers.append(rec)
        else:
            agent["findings"] += 1
            self.findings.append(rec)
        return {"recorded": True}

    def board(self, agent):
        if self.arm == "solo":
            return {"board": [], "note": "There is no shared board in this run."}
        if self.arm == "numbers":
            best = {}
            for t in self.tests:
                if t["config"] not in best or t["measured"] > best[t["config"]]["measured"]:
                    best[t["config"]] = t
            rows = sorted(best.values(), key=lambda t: -t["measured"])[:10]
            return {"board": [{"config": t["config"], "score": t["measured"], "by": t["agent"]} for t in rows]}
        if self.arm == "lines":
            return {"board": self.lines()}
        # Everything written down is shared: findings and hand-overs. A hand-over
        # replaces the same researcher's earlier finding for the same configuration.
        latest = {}
        for f in self.findings + self.handovers:
            latest[(f["agent"], f["config"])] = f
        rows = sorted(latest.values(), key=lambda f: -f["estimate"])[:10]
        return {"board": [{"config": f["config"], "estimate": f["estimate"], "low": f["low"], "high": f["high"],
                           "note": f["note"], "by": f["agent"]} for f in rows]}


LINE_RADIUS, LINES_SHOWN = 8, 6


def lines_of_work(tests):
    """Group every tested configuration into lines of work: a line is everything
    within LINE_RADIUS dials of its head, and heads are taken greedily by best
    single measurement. Returns lines, best first."""
    ham = lambda a, b: sum(x != y for x, y in zip(a, b))  # noqa: E731
    best = {}
    for t in tests:
        if t["config"] not in best or t["measured"] > best[t["config"]]["measured"]:
            best[t["config"]] = t
    ranked = sorted(best.values(), key=lambda t: -t["measured"])
    lines = []
    for t in ranked:
        if all(ham(t["config"], l["head"]) > LINE_RADIUS for l in lines):
            lines.append({"head": t["config"], "top": [], "agents": set(), "tests": 0})
    home = {}
    for t in ranked:                                  # each configuration belongs to the best line that reaches it
        l = next(l for l in lines if ham(t["config"], l["head"]) <= LINE_RADIUS)
        home[t["config"]] = l
        if len(l["top"]) < 2:
            l["top"].append({"config": t["config"], "score": t["measured"]})
    for t in tests:
        l = home[t["config"]]
        l["tests"] += 1
        l["agents"].add(t["agent"])
    return lines


def _lines(self):
    return [{"line": i + 1, "top": l["top"], "researchers": len(l["agents"]), "tests": l["tests"]}
            for i, l in enumerate(lines_of_work(self.tests)[:LINES_SHOWN])]


Lab.lines = _lines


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
            url = urlparse(self.path)
            if url.path == "/health":
                return {"ok": True, "arm": lab.arm}
            if url.path == "/admin/register":
                if body.get("admin_key") != lab.admin_key:
                    raise PermissionError("not allowed")
                token = secrets.token_hex(12)
                lab.agents[token] = {"name": body["name"], "left": int(body["tests"]), "tests": 0,
                                     "findings": 0, "handover": None}
                lab.emit({"kind": "register", "agent": body["name"], "tests": int(body["tests"])})
                return {"token": token}
            token = body.get("token") or parse_qs(url.query).get("token", [""])[0]
            agent = lab.agents.get(token)
            if agent is None:
                raise PermissionError("unknown token")
            if url.path == "/test":
                return lab.test(agent, body.get("configs", []))
            if url.path == "/finding":
                return lab.finding(agent, body)
            if url.path == "/handover":
                return lab.finding(agent, body, final=True)
            if url.path == "/board":
                return lab.board(agent)
            if url.path == "/status":
                return {"tests_left": agent["left"], "findings": agent["findings"], "handed_over": agent["handover"] is not None}
            raise ValueError("unknown request")

        def do(self):
            try:
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                with lab.lock:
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
    ap.add_argument("--family", default="deceptive")
    ap.add_argument("--world-seed", type=int, required=True)
    ap.add_argument("--sigma", type=float, required=True)
    ap.add_argument("--arm", choices=("solo", "numbers", "rich", "lines"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--resume", action="store_true", help="reload the record already in --out")
    args = ap.parse_args()
    lab = Lab(args.family, args.world_seed, args.sigma, args.arm, args.out, os.environ["LAB_ADMIN_KEY"], args.resume)
    ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(lab)).serve_forever()
