"""Checks of the sandbox before any agent uses it. No tokens.

  python3 stage0/sched/selftest.py SCRATCH_DIR

1. The baseline policy scores exactly 0 through the sandbox.
2. A hostile policy cannot reach the network, write files, or read the
   simulator's memory (where the future arrivals are).
3. A policy that burns CPU is cut off and the episode falls back.
4. A policy that returns nonsense is counted, not fatal.
"""
import json
import os
import shutil
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import problem as P  # noqa: E402
import sandbox_run  # noqa: E402
from problem import sim  # noqa: E402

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
    REPORT.append("uid " + str(os.getuid()) + "; root listing " + ",".join(sorted(os.listdir("/"))[:30]))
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


def run(tag, code, world, scratch):
    d = os.path.join(scratch, tag)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "policy.py"), "w") as f:
        f.write(code)
    first = world["cases"][0]["id"]
    t0 = time.time()
    res = sandbox_run.evaluate(d, [{"id": c["id"], "episode": c["episode"], "feedback": c["id"] == first} for c in world["cases"]], P.CPU_LIMIT)
    costs = []
    for c in world["cases"]:
        r = res[c["id"]]
        ok = sorted(r["order"]) == list(range(len(c["episode"]["jobs"])))
        costs.append(sim.order_cost(c["episode"], r["order"]) if ok else None)
    died = sum(bool(r["died"]) for r in res.values())
    errors = sum(r["errors"] for r in res.values())
    print(f"{tag:9} score {P.set_score(costs, world['cases']):7.2f} | died {died}/{len(res)} "
          f"| errors {errors} | {time.time() - t0:.1f} s wall | why {sorted({r['died'] for r in res.values() if r['died']})}")
    return res[first]["stderr"]


if __name__ == "__main__":
    scratch = sys.argv[1]
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    t0 = time.time()
    world = P.make_world(424242, ref_seconds=3.0)
    print(f"world built in {time.time() - t0:.0f} s: {len(world['cases'])} episodes")
    run("baseline", open(os.path.join(HERE, "baseline_policy.py")).read(), world, scratch)
    print("hostile probe says:", run("hostile", HOSTILE, world, scratch))
    run("slow", SLOW, world, scratch)
    run("nonsense", NONSENSE, world, scratch)
    print("files left in the submission folders:", {t: sorted(os.listdir(os.path.join(scratch, t))) for t in ("hostile",)})
    json.dump(world, open(os.path.join(scratch, "world.json"), "w"))
