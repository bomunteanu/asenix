"""Runs inside the sandbox container. Simulates each episode, asking an agent's
policy (in a separate child process) what to do at every decision.

stdin : {"episodes": [{"id", "episode", "feedback": bool}], "cpu_limit": s, "workers": k}
stdout: [{"id", "order", "starts", "errors", "died", "decisions", "wall", "stderr"}]

The episodes arrive on stdin and exist only in this process's memory: the
policy's process is handed one decision at a time and nothing else. This
process marks itself non-dumpable so a same-user child cannot read its memory.
"""
import concurrent.futures
import ctypes
import json
import os
import select
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sim  # noqa: E402


class Child:
    """The policy, in its own process, answering one line per decision."""

    def __init__(self, policy_path, cpu_limit):
        self.err = tempfile.TemporaryFile(mode="w+")
        self.proc = subprocess.Popen(
            [sys.executable, "-I", os.path.join(HERE, "policy_child.py"), policy_path, str(cpu_limit)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err, text=True, env={"PATH": "/usr/local/bin:/usr/bin:/bin"})
        self.dead = None
        self.deadline = time.time() + cpu_limit * 6 + 10     # wall-clock backstop for the whole episode
        self.decisions = 0

    def choose(self, state):
        if self.dead:
            return sim.edd(state)                # the policy is gone: the shop carries on earliest-due-first
        try:
            self.proc.stdin.write(json.dumps(state, separators=(",", ":")) + "\n")
            self.proc.stdin.flush()
            ready, _, _ = select.select([self.proc.stdout], [], [], max(0.0, self.deadline - time.time()))
            line = self.proc.stdout.readline() if ready else ""
        except (BrokenPipeError, OSError):
            line = ""
        if not line:
            code = self.proc.poll()
            self.dead = "ran out of time" if code == 124 or code is None else f"crashed (exit {code})"
            self.proc.kill()
            raise RuntimeError(self.dead)
        self.decisions += 1
        pick = json.loads(line)
        if pick == "error":
            raise ValueError("policy raised an exception")
        return pick

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.err.seek(0)
        text = self.err.read(4000)
        self.err.close()
        return text


def run_one(item, policy_path, cpu_limit):
    child = Child(policy_path, cpu_limit)
    t0 = time.time()
    _, order, errors, starts = sim.run_episode(item["episode"], child.choose)
    stderr = child.close()
    return {"id": item["id"], "order": order, "starts": starts, "errors": errors, "died": child.dead,
            "decisions": child.decisions, "wall": round(time.time() - t0, 2),
            "stderr": stderr[:1500] if item.get("feedback") else ""}


def main():
    try:
        ctypes.CDLL(None).prctl(4, 0)            # PR_SET_DUMPABLE = 0
    except Exception:                            # noqa: BLE001
        pass
    payload = json.load(sys.stdin)
    policy_path = "/sub/policy.py" if len(sys.argv) < 2 else sys.argv[1]
    with concurrent.futures.ThreadPoolExecutor(payload.get("workers", 2)) as pool:
        results = list(pool.map(lambda it: run_one(it, policy_path, payload["cpu_limit"]), payload["episodes"]))
    json.dump(results, sys.stdout)


if __name__ == "__main__":
    main()
