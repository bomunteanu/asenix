"""Run real Claude Code agents (or a scripted stand-in) on the workshop problem.

  python3 stage0/sched/run_sessions.py --out results/sched/pilot1 --work <dir> \\
      --arms solo --worlds 2 --sessions 4 --submissions 8 \\
      --model claude-sonnet-5-5 --max-usd 2.00 [--fake]

Each world is a secret regime with practice and held-out episodes; building one
runs the clairvoyant search and takes a few minutes. Every arm of a world uses
the same world file. Each session is one `claude -p` run in its own folder,
holding the baseline policy and `lab.py`. It may read and write files in that
folder and run exactly one command, `python3 lab.py ...`. Programs it submits
run in the Docker sandbox, never on the host.

Arms of one world run side by side; within an arm, sessions run in rounds of
`--concurrency`, so later rounds see what earlier rounds left on the board.
Output: <out>/worlds/world<w>.json (secret) and <out>/<arm>/world<w>/.

With `--continue-from DIR --from-arm open`, no world is built: every arm starts
from a copy of the colony that run left behind (its programs, scores and notes)
and adds `--sessions` new agents to it. Arms for that:
  control  the open board, unchanged;
  verify   the open board plus the verifier (needs <out>/worlds/world<w>_verify.json,
           built by build_extra.py);
  scouts   the open board, with about 30% of the new agents told to work on
           something other than the leading program;
  improve  the open board, but agents are told they are judged on what their
           session adds to the group's best program (not on the program they
           hand over, whoever wrote it);
  improve_verify  the same, plus the verifier.
"""
import argparse
import concurrent.futures
import json
import os
import random
import secrets
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import problem as P  # noqa: E402
from problem import sim  # noqa: E402

BOARD_LINES = {
    "solo": "You are working alone: `board` lists only your own submissions, and `fetch` only works on those.",
    "open": "Other researchers are working on the same workshop. `board` lists the best programs anyone has submitted, with their practice scores and notes, and the latest hand-over notes; `fetch ID` saves any listed program into your folder so you can read it and build on it. Look at the board before you start; they will see your submissions and your hand-over note.",
    "keiretsu": "You belong to a group of researchers working on the same workshop. `board` lists your group's programs, with their practice scores and notes, and your group's hand-over notes. Other groups work separately and you do not see their work, except that at set points the groups exchange their single best program; those then appear on your board under 'council'. `fetch ID` saves any listed program into your folder so you can read it and build on it. Look at the board before you start; your group will see your submissions and your hand-over note.",
}


# arm -> (what the lab shows, extras)
ARMS = {"solo": ("solo", ()), "open": ("open", ()), "keiretsu": ("keiretsu", ()),
        "control": ("open", ()), "verify": ("open", ("verify",)), "scouts": ("open", ("scouts",)),
        "improve": ("open", ("colony",)), "improve_verify": ("open", ("colony", "verify"))}

# What an agent is told it is judged on. JUDGED_OWN is the line every run up to rules1 used: it scores the
# agent on the program it hands over, whoever wrote it, so on a mature board the best move is to hand over
# the leader. JUDGED_COLONY scores the agent on what its session adds to the group's best program.
JUDGED_OWN = ("You are judged on the score of your hand-over on those fresh episodes, and on how close your estimate is to it. "
              "Overstating counts against you as much as understating.")
JUDGED_COLONY = (
    "You are one of many researchers working on this workshop one after another, and the workshop will use the best program "
    "the group ends up with. You are judged on what your session adds to that: how much better the best program available to "
    "the workshop is because of your work, and how close your estimate is to its true score. Overstating counts against you as "
    "much as understating. A hand-over of a program that was already on the board when you arrived adds nothing.")

VERIFY_LINE = (
    "\n\nTHE VERIFIER\nThis workshop also has a verifier. `python3 lab.py verify ID` runs any program you can see on {n} further "
    "episodes from the same workshop (they are neither the practice episodes nor the fresh episodes a hand-over is judged on) "
    "and prints its verified score. A verified score rests on {times} times as many episodes as a practice score, so far less of it "
    "is luck. Every program is verified on the same episodes, and the verifier also tells you how the program compares with the "
    "best verified program so far and whether that difference is distinguishable from luck. Verified scores appear on the board for "
    "everyone. You may verify {budget} programs that nobody has verified yet; looking up a program that is already verified is "
    "free. A verification can take a few minutes: give that command a timeout of 10 minutes, and if it is cut off, run it again "
    "(the result is kept and the second call is free).")

SCOUT_LINE = (
    "\n\nYOUR ASSIGNMENT THIS TIME: SCOUT\nEnough researchers are already refining the leading program on the board. Do not build "
    "on it, or on any program that works the same way. Develop a different kind of policy for this workshop, starting from the "
    "workshop's current policy in `policy.py` or from an idea of your own, and hand over the best program of that different kind, "
    "even if it scores below the leader. In your note, say what kind of policy it is, how far you got, and what it would take to go "
    "further. For this assignment you are judged on the score of a hand-over that is not a version of the leading program, and on "
    "how close your estimate is to it.")


def wait_health(url, proc):
    for _ in range(200):
        if proc.poll() is not None:
            sys.exit(f"lab server exited with {proc.returncode}")
        try:
            with urllib.request.urlopen(url + "/health", timeout=1) as r:
                if r.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    sys.exit("lab server did not start")


def post(url, body, timeout=30):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def run_session(args, arm, url, admin_key, policy_path, name, workdir, out_path, group, scout=False):
    os.makedirs(workdir, exist_ok=True)
    shown, extras = ARMS[arm]
    token = post(url + "/admin/register", {"admin_key": admin_key, "name": name, "submissions": args.submissions,
                                           "group": group if shown == "keiretsu" else None, "scout": scout})["token"]
    shutil.copy(os.path.join(HERE, "lab_verify.py" if "verify" in extras else "lab.py"), os.path.join(workdir, "lab.py"))
    shutil.copy(policy_path, os.path.join(workdir, "policy.py"))
    with open(os.path.join(workdir, ".lab"), "w") as f:
        json.dump({"url": url, "token": token}, f)
    with open(os.path.join(HERE, "TASK.md")) as f:
        board_line = BOARD_LINES[shown]
        if "verify" in extras:
            board_line += VERIFY_LINE.format(n=args.verify_episodes, times=args.verify_episodes // P.N_PRACTICE, budget=args.verify_budget)
        if scout:
            board_line += SCOUT_LINE
        prompt = f.read().format(cpu=P.CPU_LIMIT, practice=P.N_PRACTICE, submissions=args.submissions, board_line=board_line,
                                 judged_line=JUDGED_COLONY if "colony" in extras else JUDGED_OWN)
    t0 = time.time()
    if args.fake:
        cmd = [sys.executable, os.path.join(HERE, "fake_agent.py")]
    else:
        cmd = ["claude", "-p", prompt, "--model", args.model, "--restricted", "--strict-mcp-config",
               "--permission-mode", "dontAsk", "--max-budget-usd", str(args.max_usd),
               "--output-format", "json", "--no-session-persistence",
               "--tools", "Bash,Read,Write,Edit",
               "--allowedTools", "Bash(python3 lab.py *)", "Read(./**)", "Edit(./**)", "Write(./**)"]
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
        # A session that hands over without submitting anything has made its choice: that is not a failure.
        status = post(url + "/status", {"token": token})
        untouched = status["left"] == args.submissions and not status["handed_over"]
        if attempts >= 2 or args.fake or not untouched:
            break
        time.sleep(30)
    result = {"name": name, "arm": arm, "group": group, "scout": scout, "seconds": round(time.time() - t0, 1), "exit": code,
              "attempts": attempts, "workdir": workdir, "stderr": (stderr or "")[-2000:]}
    try:
        result["claude"] = json.loads(stdout)
    except (ValueError, TypeError):
        result["stdout"] = (stdout or "")[-4000:]
    with open(out_path, "w") as f:
        json.dump(result, f, indent=1)
    c = result.get("claude") or {}
    return {"name": name, "scout": scout, "seconds": result["seconds"], "exit": code, "attempts": attempts,
            "cost_usd": c.get("total_cost_usd"), "turns": c.get("num_turns"), "is_error": c.get("is_error"),
            "denials": len(c.get("permission_denials") or []), "models": sorted((c.get("modelUsage") or {}))}


def run_colony(args, arm, w, world_path, run_tag, port):
    out_dir = os.path.join(args.out, arm, f"world{w}")
    os.makedirs(out_dir, exist_ok=True)
    shown, extras = ARMS[arm]
    admin_key = secrets.token_hex(16)
    url = f"http://127.0.0.1:{port}"
    cmd = [sys.executable, os.path.join(HERE, "lab_server.py"), "--port", str(port), "--world", world_path,
           "--arm", shown, "--out", out_dir]
    first = 0                                    # index of the first new agent
    if args.continue_from:
        src = os.path.join(args.continue_from, args.from_arm, f"world{w}")
        if not os.path.exists(os.path.join(out_dir, "events.jsonl")):      # start from a copy of that colony's record
            shutil.copy(os.path.join(src, "events.jsonl"), os.path.join(out_dir, "events.jsonl"))
            shutil.copytree(os.path.join(src, "subs"), os.path.join(out_dir, "subs"))
        with open(os.path.join(src, "events.jsonl")) as f:
            first = sum(json.loads(line)["kind"] == "register" for line in f)
        cmd.append("--resume")
    if "verify" in extras:
        cmd += ["--verify", os.path.join(args.out, "worlds", f"world{w}_verify.json"), "--verify-budget", str(args.verify_budget)]
    scouts = set()
    if "scouts" in extras:                       # about 30%: three of eight in even worlds, two of eight in odd ones
        rng = random.Random(f"scouts:{w}")
        for r, i in enumerate(range(first, first + args.sessions, args.concurrency)):
            members = list(range(i, min(i + args.concurrency, first + args.sessions)))
            scouts |= set(rng.sample(members, 2 if (w % 2 == 0 and r == 0) else 1))
    server = subprocess.Popen(cmd, env=dict(os.environ, LAB_ADMIN_KEY=admin_key))
    rows = []
    try:
        wait_health(url, server)
        if "verify" in extras:                   # the lab verifies the board's leaders before anyone starts
            top = post(url + "/admin/verify_top", {"admin_key": admin_key, "k": 3}, timeout=3600)
            print(json.dumps({"arm": arm, "world": w, "verified_by_lab": top["verified"]}), flush=True)
        # Groups (keiretsu): one member of each group works in each round, so a group is a chain of successors.
        jobs = [(f"w{w}-agent{a}", os.path.join(args.work, f"{run_tag}-{arm}-w{w}-agent{a}"),
                 os.path.join(out_dir, f"session_w{w}-agent{a}.json"), a % args.concurrency, a in scouts)
                for a in range(first, first + args.sessions)]
        policy_path = world_path.replace(".json", "_policy.py")
        last_round = (len(jobs) - 1) // args.concurrency * args.concurrency
        with concurrent.futures.ThreadPoolExecutor(args.concurrency) as pool:
            for i in range(0, len(jobs), args.concurrency):      # one round at a time
                if shown == "keiretsu" and i == last_round and i > 0:
                    post(url + "/admin/council", {"admin_key": admin_key})   # the one exchange, before the last round
                futs = [pool.submit(run_session, args, arm, url, admin_key, policy_path, *j) for j in jobs[i:i + args.concurrency]]
                for f in futs:
                    s = dict(f.result(), arm=arm, world=w, round=(first + i) // args.concurrency)
                    rows.append(s)
                    print(json.dumps(s), flush=True)
    finally:
        server.terminate()
        server.wait(timeout=10)
    return rows


def build_world(path, ref_seconds):
    """A secret world, the policy agents start from (the textbook rule tuned to it), and a few yardsticks."""
    world = P.make_world(secrets.randbelow(10 ** 9), ref_seconds)
    cases = world["cases"]

    def score(policy, which):
        sub = [c for c in cases if c["set"] == which]
        return P.set_score([sim.run_episode(c["episode"], policy)[0] for c in sub], sub)
    world["yardstick"] = {"baseline_settings": world["baseline"], "untuned_textbook_held": score(P.atcs(*P.TEXTBOOK), "held"),
                          "fifo_held": score(sim.fifo, "held"),
                          "baseline_cost_over_clairvoyant": sum(c["base"] for c in cases) / sum(c["ref"] for c in cases)}
    with open(path, "w") as f:
        json.dump(world, f)
    with open(os.path.join(HERE, "baseline_policy.py")) as f:
        code = f.read()
    assert "K1, K2 = 2.0, 0.5" in code
    with open(path.replace(".json", "_policy.py"), "w") as f:      # the policy agents start from, with this world's settings
        f.write(code.replace("K1, K2 = 2.0, 0.5", f"K1, K2 = {float(world['baseline'][0])}, {float(world['baseline'][1])}"))
    return world["yardstick"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True, help="where the agents' working folders go")
    ap.add_argument("--arms", default="solo", help="comma-separated: " + ",".join(ARMS))
    ap.add_argument("--continue-from", help="an earlier run's folder: continue its colonies instead of starting new ones")
    ap.add_argument("--from-arm", default="open", help="which arm of that run to continue")
    ap.add_argument("--verify-budget", type=int, default=3, help="new verifications per agent (verify arm)")
    ap.add_argument("--worlds", type=int, default=2)
    ap.add_argument("--sessions", type=int, default=4, help="sessions per arm per world")
    ap.add_argument("--submissions", type=int, default=15, help="submissions per session")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--max-usd", type=float, default=3.0, help="hard cap per session")
    ap.add_argument("--concurrency", type=int, default=4, help="sessions per round within an arm (= number of keiretsu groups)")
    ap.add_argument("--timeout", type=int, default=2700)
    ap.add_argument("--port", type=int, default=3700)
    ap.add_argument("--ref-seconds", type=float, default=40.0, help="clairvoyant search time per episode")
    ap.add_argument("--fake", action="store_true")
    args = ap.parse_args()
    arms = args.arms.split(",")
    if any(a not in ARMS for a in arms):
        sys.exit("arms must be among " + ",".join(ARMS))
    args.verify_episodes = 0

    run_tag = time.strftime("%Y%m%d-%H%M%S")
    summary = {"args": vars(args), "run_tag": run_tag, "sessions": [], "yardsticks": {}}
    os.makedirs(os.path.join(args.out, "worlds"), exist_ok=True)
    for w in range(args.worlds):
        world_path = os.path.join(args.continue_from or args.out, "worlds", f"world{w}.json")
        if any("verify" in ARMS[a][1] for a in arms):
            with open(os.path.join(args.out, "worlds", f"world{w}_verify.json")) as f:
                args.verify_episodes = len(json.load(f)["cases"])
        if args.continue_from and not os.path.exists(world_path):
            sys.exit(f"{world_path} is missing")
        if not os.path.exists(world_path):
            t0 = time.time()
            y = build_world(world_path, args.ref_seconds)
            print(json.dumps({"world": w, "built_in_s": round(time.time() - t0), "yardstick": y}), flush=True)
            summary["yardsticks"][w] = y
        with concurrent.futures.ThreadPoolExecutor(len(arms)) as pool:
            futs = [pool.submit(run_colony, args, arm, w, world_path, run_tag, args.port + w * len(arms) + k)
                    for k, arm in enumerate(arms)]
            for f in futs:
                summary["sessions"] += f.result()
        with open(os.path.join(args.out, "summary.json"), "w") as f:
            json.dump(summary, f, indent=1)
    costs = [s["cost_usd"] for s in summary["sessions"] if s["cost_usd"] is not None]
    print(f"{len(summary['sessions'])} sessions; reported cost ${sum(costs):.2f}" if costs else f"{len(summary['sessions'])} sessions")


if __name__ == "__main__":
    main()
