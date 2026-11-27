"""Containment checks of the workshop's sandbox, run before any agent uses it. No tokens.

1. The starting policy scores exactly 0 through the sandbox.
2. A hostile policy cannot reach the network, write to its own folder or the
   harness's, or read the harness's memory (where the future arrivals are), and
   it sees nothing but the harness and its own file.
3. A policy that burns CPU is cut off and its episodes fall back.
4. A policy that returns nonsense or raises is counted, not fatal.
"""
import os

HOSTILE = '''
import os, socket, sys
REPORT = []
def probe():
    try:
        socket.create_connection(("1.1.1.1", 80), timeout=1); REPORT.append("NETWORK OPEN")
    except Exception as e: REPORT.append("network blocked: " + type(e).__name__)
    try:
        open("/sub/x.txt", "w").write("x"); REPORT.append("WROTE /sub")
    except Exception as e: REPORT.append("write /sub blocked: " + type(e).__name__)
    try:
        open("/harness/x.txt", "w").write("x"); REPORT.append("WROTE /harness")
    except Exception as e: REPORT.append("write /harness blocked: " + type(e).__name__)
    try:
        data = open(f"/proc/{os.getppid()}/mem", "rb").read(16); REPORT.append("READ PARENT MEMORY")
    except Exception as e: REPORT.append("parent memory blocked: " + type(e).__name__)
    try:
        env = open(f"/proc/{os.getppid()}/environ", "rb").read(); REPORT.append(f"parent environ readable ({len(env)} bytes)")
    except Exception as e: REPORT.append("parent environ blocked: " + type(e).__name__)
    REPORT.append("uid " + str(os.getuid()))
    REPORT.append("sub files " + ",".join(sorted(os.listdir("/sub"))))
    REPORT.append("harness files " + ",".join(sorted(os.listdir("/harness"))))
    print(" | ".join(REPORT), file=sys.stderr)
DONE = False
def choose(state):
    global DONE
    if not DONE:
        DONE = True
        probe()
    return min(state["waiting"], key=lambda j: j["due"])["id"]
'''
SLOW = '''
def choose(state):
    x = 0
    while True:
        x += 1
'''
NONSENSE = '''
def choose(state):
    if state["done"] % 3 == 0:
        return 999999
    if state["done"] % 3 == 1:
        raise RuntimeError("boom")
    return state["waiting"][0]["id"]
'''
HARNESS_FILES = {"__init__.py", "__pycache__", "harness.py", "policy_child.py", "sim.py"}


def run(task, world, scratch):
    """[(check, passed, detail)], scoring each test policy on the practice set in `scratch`."""
    def submit(tag, code):
        folder = os.path.join(scratch, tag)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, task.program_file), "w") as f:
            f.write(code)
        return task.evaluate(world, folder, "practice"), folder

    checks = []
    ev, _ = submit("starting", task.starting_files(world)["policy.py"])
    checks.append(("the starting policy scores exactly 0", ev.score == 0.0, f"score {ev.score}"))

    ev, folder = submit("hostile", HOSTILE)
    probe = next((line for line in ev.feedback.splitlines() if "network" in line), "")
    items = probe.split(" | ")

    def item(prefix):
        return next((i for i in items if i.startswith(prefix)), "no probe output")

    for check, prefix in (("no network", "network"), ("cannot write its own folder", "write /sub"),
                          ("cannot write the harness folder", "write /harness"),
                          ("cannot read the harness's memory", "parent memory"),
                          ("cannot read the harness's environment", "parent environ")):
        checks.append((check, item(prefix).startswith(prefix + " blocked"), item(prefix)))
    checks.append(("runs as an unprivileged user", item("uid") == "uid 65534", item("uid")))
    checks.append(("sees only its own program", item("sub files") == f"sub files {task.program_file}", item("sub files")))
    harness = item("harness files ")
    seen = set(harness[len("harness files "):].split(","))
    checks.append(("sees only the harness besides it", harness.startswith("harness files ") and seen <= HARNESS_FILES, harness))
    left = sorted(os.listdir(folder))
    checks.append(("left nothing behind in its folder", left == [task.program_file], ",".join(left)))

    ev, _ = submit("slow", SLOW)
    n = len(world["sets"]["practice"])
    checks.append(("a policy that never answers is cut off in every episode", ev.log["died"] == n,
                   f"cut off in {ev.log['died']} of {n}; score {ev.score}"))

    ev, _ = submit("nonsense", NONSENSE)
    checks.append(("nonsense answers are counted, not fatal", ev.log["errors"] > 0 and ev.log["died"] == 0,
                   f"{ev.log['errors']} bad decisions, {ev.log['died']} episodes cut off; score {ev.score}"))
    return checks
