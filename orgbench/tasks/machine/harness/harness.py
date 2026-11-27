"""Runs inside the sandbox container for the machine tasks. Loads an agent's predictor in a
child process and asks it for one prediction per setting.

stdin : {"settings": [dict, ...], "cpu_limit": seconds}
stdout: {"predictions": [...], "died": null or why, "printed": first 1500 characters it printed}

Only the test settings come in: the truth and the scoring stay on the host. The CPU
limit covers loading the program (where it may fit a model to data.json) and every
prediction together.
"""
import json
import os
import select
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    payload = json.load(sys.stdin)
    cpu = float(payload["cpu_limit"])
    err = tempfile.TemporaryFile(mode="w+")
    child = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "program_child.py"), "/sub/predictor.py", str(cpu)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True, cwd="/sub",
                             env={"PATH": "/usr/local/bin:/usr/bin:/bin"})
    child.stdin.write(json.dumps(payload["settings"]))
    child.stdin.close()
    predictions, deadline = [], time.time() + 3 * cpu + 30          # a wall-clock backstop, for a program that sleeps
    while True:
        ready, _, _ = select.select([child.stdout], [], [], max(0.0, deadline - time.time()))
        line = child.stdout.readline() if ready else ""
        if not line:
            break
        predictions.append(json.loads(line))
    try:
        code = child.wait(timeout=1.0 if len(predictions) < len(payload["settings"]) else max(1.0, deadline - time.time()))
    except subprocess.TimeoutExpired:
        child.kill()
        code = child.wait()
    died = None
    if len(predictions) < len(payload["settings"]):
        died = "ran out of time" if code in (124, -9) else f"stopped (exit {code})"
    err.seek(0)
    json.dump({"predictions": predictions, "died": died, "printed": err.read(1500)}, sys.stdout)


if __name__ == "__main__":
    main()
