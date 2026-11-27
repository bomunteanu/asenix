"""The sandbox: the only place an agent's program ever runs.

`run` starts a locked-down Docker container that sees two folders, both
read-only: the task's harness folder at /harness and the one submission at
/sub. The container has no network, a read-only file system, no capabilities,
a non-root user and capped memory, processes and CPUs. The harness gets its
input as JSON on stdin and answers with JSON on stdout; scoring happens on the
host. Each task brings its own harness folder (see orgbench/tasks/workshop/harness/).
"""
import json
import os
import secrets

from . import children

IMAGE = "python:3.12-slim"


class SandboxError(RuntimeError):
    """The lab, not the program, failed: the container did not run or did not answer."""


def run(harness_dir, submission_dir, payload, cpus=4, timeout=420):
    """Run /harness/harness.py on `payload` against the submission and return its parsed answer."""
    name = "orgbench-" + secrets.token_hex(6)
    cmd = ["docker", "run", "--rm", "-i", "--name", name,
           "--network", "none", "--cpus", str(cpus), "--memory", "1g",
           "--pids-limit", "128", "--read-only", "--tmpfs", "/tmp:size=32m", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "--user", "65534:65534",
           "-v", f"{os.path.abspath(harness_dir)}:/harness:ro", "-v", f"{os.path.abspath(submission_dir)}:/sub:ro",
           IMAGE, "python", "-I", "/harness/harness.py"]
    try:
        code, out, err = children.run(cmd, input=json.dumps(payload), timeout=timeout, on_kill=["docker", "rm", "-f", name])
    except OSError as e:
        raise SandboxError(f"docker could not be started: {e}")
    if code is None:
        raise SandboxError("the sandbox did not finish in time")
    try:
        return json.loads(out)
    except ValueError:
        raise SandboxError(f"the sandbox failed: {err[-400:]}")
