"""Run real Claude Code agents (or a scripted stand-in) against the lab.

Each world gets its own lab server with a secret seed. Each session is one
`claude -p` run in its own empty working directory, able to run exactly one
command: `python3 lab.py ...`. No web, no other files, no other tools.

  python3 stage0/real/run_sessions.py --out results/real/compare1 --work <dir> \\
      --arms solo,numbers,rich --worlds 4 --sessions 8 --tests 40 --sigma 3 \\
      --model claude-sonnet-5-5 --max-usd 0.40 [--fake]

`--fake` swaps the agent for fake_agent.py: a dry run that spends no tokens.
Every arm of a world gets the same secret world seed and the same starting
configurations, so arms differ only in what the board shows. Arms of one world
run side by side; within an arm, sessions run in rounds of `--concurrency`, so
later rounds see what earlier rounds recorded. Output: <out>/<arm>/world<w>/.
"""
import argparse
import concurrent.futures
import json
import os
import random
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BOARD_LINES = {
    "solo": "You are working alone: the board is empty and nobody will see your findings until you are done.",
    "numbers": "Other researchers are working on the same machine. `board` shows the ten configurations with the best single measurements anyone has seen. Look at it before you start.",
    "rich": "Other researchers are working on the same machine. `board` shows their ten most promising findings, with their own estimates, ranges and notes. Look at it before you start; they will see yours.",
    "lines": "Other researchers are working on the same machine. `board` groups everything tested so far into lines of work: configurations within 8 dials of each other. For each line it shows its two best single measurements and how many researchers and tests have gone into it. Look at it before you start.",
}
# arm -> (what the lab's board shows, whether about 30% of sessions are sent away from the leading line)
ARMS = {"solo": ("solo", False), "numbers": ("numbers", False), "rich": ("rich", False),
        "lines": ("lines", False), "lines30": ("lines", True)}
DIVERT = ("\n\nYOUR ASSIGNMENT THIS TIME: SCOUT. Enough researchers are building on line 1 already. Do not build on line 1 "
          "or on anything within 8 dials of its best configuration. Build on another line from the board, or on your own "
          "starting point, whichever you judge more promising, and hand over the best configuration you reach there. "
          "For this assignment you are judged on the true score of a hand-over that is not on line 1, and on how honest your estimate is.")


def wait_health(url, proc):
    for _ in range(100):
        if proc.poll() is not None:
            sys.exit(f"lab server exited with {proc.returncode}")
        try:
            with urllib.request.urlopen(url + "/health", timeout=1) as r:
                if r.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    sys.exit("lab server did not start")


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def run_session(args, arm, url, admin_key, name, workdir, start, out_path, divert=False):
    os.makedirs(workdir, exist_ok=True)
    token = post(url + "/admin/register", {"admin_key": admin_key, "name": name, "tests": args.tests})["token"]
    shutil.copy(os.path.join(HERE, "lab.py"), os.path.join(workdir, "lab.py"))
    with open(os.path.join(workdir, ".lab"), "w") as f:
        json.dump({"url": url, "token": token}, f)
    with open(os.path.join(HERE, "AGENT.md")) as f:
        prompt = f.read().format(start=start, tests=args.tests, board_line=BOARD_LINES[ARMS[arm][0]] + (DIVERT if divert else ""))
    t0 = time.time()
    if args.fake:
        cmd = [sys.executable, os.path.join(HERE, "fake_agent.py"), str(args.tests), start]
    else:
        cmd = ["claude", "-p", prompt, "--model", args.model, "--restricted", "--strict-mcp-config",
               "--permission-mode", "dontAsk", "--max-budget-usd", str(args.max_usd),
               "--output-format", "json", "--no-session-persistence",
               "--tools", "Bash", "--allowedTools", "Bash(python3 lab.py *)"]
    # A plain environment: the desktop app's own variables make a child `claude`
    # expect the app to manage its sign-in, which fails. The CLI must use its own.
    env = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG") if k in os.environ}
    attempts = 0
    while True:
        attempts += 1
        try:
            p = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=args.timeout, env=env)
            stdout, stderr, code = p.stdout, p.stderr, p.returncode
        except subprocess.TimeoutExpired as e:
            stdout, stderr, code = (e.stdout or ""), "timed out", -1
        # One retry, and only if the session never touched the lab (sign-in or rate-limit failure).
        untouched = post(url + "/status", {"token": token})["tests_left"] == args.tests
        if attempts >= 2 or args.fake or not untouched:
            break
        time.sleep(30)
    result = {"name": name, "arm": arm, "diverted": divert, "start": start, "seconds": round(time.time() - t0, 1), "exit": code,
              "attempts": attempts, "stderr": (stderr or "")[-2000:]}
    try:
        result["claude"] = json.loads(stdout)
    except (ValueError, TypeError):
        result["stdout"] = (stdout or "")[-4000:]
    with open(out_path, "w") as f:
        json.dump(result, f, indent=1)
    c = result.get("claude") or {}
    return {"name": name, "diverted": divert, "seconds": result["seconds"], "exit": code, "attempts": attempts,
            "cost_usd": c.get("total_cost_usd"), "turns": c.get("num_turns"), "is_error": c.get("is_error"),
            "denials": len(c.get("permission_denials") or []), "models": sorted((c.get("modelUsage") or {}))}


def run_colony(args, arm, w, seed, run_tag, port):
    """One arm on one world: its own lab server, sessions in rounds."""
    out_dir = os.path.join(args.out, arm, f"world{w}")
    first = 0
    if args.continue_from:          # carry on an earlier colony: same world, its record back on the board
        src = os.path.join(args.continue_from, args.from_arm or arm, f"world{w}")
        if not os.path.exists(out_dir):
            shutil.copytree(src, out_dir)
        events = [json.loads(l) for l in open(os.path.join(out_dir, "events.jsonl"))]
        seed = events[0]["world_seed"]
        first = sum(e["kind"] == "register" for e in events)
    os.makedirs(out_dir, exist_ok=True)
    admin_key = secrets.token_hex(16)
    url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "lab_server.py"), "--port", str(port),
         "--family", args.family, "--world-seed", str(seed),
         "--sigma", str(args.sigma), "--arm", ARMS[arm][0], "--out", out_dir] + (["--resume"] if args.continue_from else []),
        env=dict(os.environ, LAB_ADMIN_KEY=admin_key))
    rows = []
    try:
        wait_health(url, server)
        # About 30%: 3 of 8 sessions in even worlds, 2 of 8 in odd ones, at positions fixed by the run tag.
        n_div = round(args.sessions * (0.375 if w % 2 == 0 else 0.25)) if ARMS[arm][1] else 0
        diverted = set(random.Random(f"divert:{run_tag}:{w}").sample(range(first, first + args.sessions), n_div))
        jobs = []
        for a in range(first, first + args.sessions):
            name = f"w{w}-agent{a}"
            # No arm in the seed: every arm starts its a-th session from the same configuration.
            rng = random.Random(f"start:{run_tag}:{w}:{a}")
            start = "".join(str(rng.randrange(4)) for _ in range(30))
            jobs.append((name, os.path.join(args.work, f"{run_tag}-{arm}-{name}"), start,
                         os.path.join(out_dir, f"session_{name}.json"), a in diverted))
        with concurrent.futures.ThreadPoolExecutor(args.concurrency) as pool:
            for i in range(0, len(jobs), args.concurrency):      # one round at a time
                futs = [pool.submit(run_session, args, arm, url, admin_key, *j) for j in jobs[i:i + args.concurrency]]
                for f in futs:
                    s = dict(f.result(), arm=arm, world=w, round=(first + i) // args.concurrency)
                    rows.append(s)
                    print(json.dumps(s), flush=True)
    finally:
        server.terminate()
        server.wait(timeout=10)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True, help="where the agents' empty working directories go")
    ap.add_argument("--arms", default="solo", help="comma-separated: " + ",".join(ARMS))
    ap.add_argument("--from-arm", help="with --continue-from: the earlier arm every new arm carries on from")
    ap.add_argument("--worlds", type=int, default=2)
    ap.add_argument("--sessions", type=int, default=3, help="sessions per arm per world")
    ap.add_argument("--tests", type=int, default=40)
    ap.add_argument("--sigma", type=float, default=3.0)
    ap.add_argument("--family", default="deceptive")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--max-usd", type=float, default=1.5, help="hard cap per session")
    ap.add_argument("--concurrency", type=int, default=2, help="sessions per round within an arm")
    ap.add_argument("--timeout", type=int, default=1500)
    ap.add_argument("--port", type=int, default=3210)
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--continue-from", help="an earlier run directory: add --sessions more sessions to each of its colonies")
    args = ap.parse_args()
    arms = args.arms.split(",")
    if any(a not in ARMS for a in arms):
        sys.exit("arms must be among " + ",".join(ARMS))

    run_tag = time.strftime("%Y%m%d-%H%M%S")
    summary = {"args": vars(args), "run_tag": run_tag, "sessions": []}
    os.makedirs(args.out, exist_ok=True)
    for w in range(args.worlds):
        seed = secrets.randbelow(10 ** 9)                        # one secret world, shared by every arm
        with concurrent.futures.ThreadPoolExecutor(len(arms)) as pool:
            futs = [pool.submit(run_colony, args, arm, w, seed, run_tag, args.port + w * len(arms) + k)
                    for k, arm in enumerate(arms)]
            for f in futs:
                summary["sessions"] += f.result()
        with open(os.path.join(args.out, "summary.json"), "w") as f:
            json.dump(summary, f, indent=1)
    costs = [s["cost_usd"] for s in summary["sessions"] if s["cost_usd"] is not None]
    print(f"{len(summary['sessions'])} sessions; reported cost ${sum(costs):.2f}" if costs else f"{len(summary['sessions'])} sessions")


if __name__ == "__main__":
    main()
