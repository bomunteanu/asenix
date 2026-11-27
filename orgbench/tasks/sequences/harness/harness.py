"""Runs inside the sandbox container for the sequences task. Loads an agent's program in a child
process (this same file, started with --child) and calls construct() once.

stdin : {"cpu_limit": seconds, "wall_limit": seconds}
stdout: {"ended": "returned" | "raised" | "unreadable" | "ran out of time" | "wall clock" | "stopped (...)",
         "returned": what construct() returned, as JSON (a returned string passes through unchanged),
         or null, "error": text or null,
         "cpu": CPU seconds used or null, "printed": the first 1500 characters the program printed}

The CPU limit covers loading the program and the call together. "wall clock" means the wait
was given up before the program had used its CPU time: either the machine was busy or the
program slept, and the host treats it as the lab's failure, not the program's. Nothing here
is trusted: the host checks what was returned and computes the energy itself.
"""
import importlib.util
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
import traceback

MOST = 1_000_000                 # characters of answer read from the child: far more than 60 pairs need


def main():
    payload = json.load(sys.stdin)
    cpu, wall = float(payload["cpu_limit"]), float(payload["wall_limit"])
    err = tempfile.TemporaryFile(mode="w+")
    child = subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "--child", "/sub/construct.py", str(cpu)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, cwd="/sub",
                             env={"PATH": "/usr/local/bin:/usr/bin:/bin"})
    raw, deadline = b"", time.time() + wall                  # a wall-clock backstop, for a busy machine or a program that sleeps
    while b"\n" not in raw and len(raw) <= MOST:
        ready, _, _ = select.select([child.stdout], [], [], max(0.0, deadline - time.time()))
        chunk = os.read(child.stdout.fileno(), 65536) if ready else b""
        if not chunk:
            break
        raw += chunk
    gave_up = b"\n" not in raw and len(raw) <= MOST and time.time() >= deadline
    try:
        code = child.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        child.kill()
        code = child.wait()
    try:
        answer = json.loads(raw.split(b"\n")[0]) if b"\n" in raw else None
    except ValueError:
        answer = None
    if len(raw) > MOST:
        answer = {"ended": "unreadable", "error": "an object of more than a million characters"}
    elif not isinstance(answer, dict):
        answer = {"ended": "wall clock" if gave_up else "ran out of time" if code == 124 else
                  "stopped (killed, most likely for using too much memory)" if code == -9 else f"stopped (exit {code})"}
    err.seek(0)
    json.dump({"ended": answer.get("ended"), "returned": answer.get("returned"), "error": answer.get("error"),
               "cpu": answer.get("cpu"), "printed": err.read(1500)}, sys.stdout)


def child(program, cpu):
    """Load the program and call construct() under the CPU limit; write one line of JSON on the original stdout."""
    signal.signal(signal.SIGPROF, lambda *a: os._exit(124))
    signal.setitimer(signal.ITIMER_PROF, cpu)
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)                                   # the program's own prints go to stderr
    sys.stdout = sys.stderr
    try:
        spec = importlib.util.spec_from_file_location("construct", program)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        result = mod.construct()
        answer = {"ended": "returned", "returned": result}
    except BaseException as e:                      # noqa: BLE001 - an agent's program may do anything
        traceback.print_exc(limit=4)
        answer = {"ended": "raised", "error": f"{type(e).__name__}: {e}"[:300]}
    answer["cpu"] = round(time.process_time(), 2)
    try:
        text = json.dumps(answer)
    except (TypeError, ValueError, RecursionError):
        text = json.dumps({"ended": "unreadable", "error": f"a {type(answer['returned']).__name__}", "cpu": answer["cpu"]})
    out.write(text + "\n")
    out.flush()
    os._exit(0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2], float(sys.argv[3]))
    else:
        main()
