"""Host side of the sandbox: run an agent's policy on a set of episodes inside a
locked-down Docker container and return the order it produced for each.

The container has no network, a read-only file system, no capabilities, a
non-root user, and sees only the harness folder and the one submission. The
episodes go in on stdin. Scoring happens on the host from the returned orders.
"""
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SANDBOX = os.path.join(HERE, "sandbox")
IMAGE = "python:3.12-slim"


def evaluate(sub_dir, cases, cpu_limit, workers=4, timeout=420):
    """cases: [{"id", "episode", "feedback"}]. Returns {id: result} or raises RuntimeError."""
    payload = {"episodes": cases, "cpu_limit": cpu_limit, "workers": workers}
    cmd = ["docker", "run", "--rm", "-i", "--network", "none", "--cpus", str(workers), "--memory", "1g",
           "--pids-limit", "128", "--read-only", "--tmpfs", "/tmp:size=32m", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "--user", "65534:65534",
           "-v", f"{SANDBOX}:/harness:ro", "-v", f"{os.path.abspath(sub_dir)}:/sub:ro",
           IMAGE, "python", "-I", "/harness/harness.py"]
    try:
        p = subprocess.run(cmd, input=json.dumps(payload), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError("the sandbox did not finish in time")
    try:
        return {r["id"]: r for r in json.loads(p.stdout)}
    except ValueError:
        raise RuntimeError(f"the sandbox failed: {p.stderr[-400:]}")
