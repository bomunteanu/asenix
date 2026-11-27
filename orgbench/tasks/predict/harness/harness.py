"""Runs inside the sandbox container for the predict task. The agent's program runs in a child
process (this same file, started with --child) that is sent the test text one character at a
time. The test text stays in this parent process, so the program never sees a character before
it has come; the child gets the training text in a file that holds nothing else.

stdin : {"train": text, "alphabet": [characters], "stretches": [texts], "cpu_limit": seconds, "wall_limit": seconds}
stdout: {"ended": "returned" | "raised" | "invalid" | "ran out of time" | "wall clock" | "stopped (...)",
         "bits": [average bits per character of each stretch] or null, "error": text or null,
         "cpu": CPU seconds the child used or null, "printed": the first 1500 characters the program printed}

The protocol. Commands to the child: b"N" (a stretch starts: step(None)), b"C" and one byte, the
index in the alphabet of the character that came (step(c)), b"Q" (quit). Each reply is one status
byte, the length of the body as 4 bytes, and the body: b"W" the weights as array('d') bytes,
b"I" (invalid) or b"R" (raised) a message, b"T" (the reply to quit) the CPU seconds used, as text.

The CPU limit covers reading the training text, loading the program and every call. "wall clock"
means the wait was given up before the program had used its CPU time, which the host treats as
the lab's failure. Nothing the child says is trusted beyond the weights: this process checks
them again and computes every cost itself.
"""
import ctypes
import importlib.util
import json
import math
import os
import select
import signal
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from array import array

FLOOR = 1e-6                     # as FLOOR in the task's text.py
MOST = 1_000_000                 # bytes in one reply: far more than any honest reply needs
TAMPERED = "the program tampered with the lab's messages or checks"


class Stop(Exception):
    """The run ends before every character was predicted: (ended, error)."""


class Gone(Exception):
    """The child closed its end without saying why: its exit code tells."""


def probability(weights, index):
    return (1 - FLOOR) * weights[index] / sum(weights) + FLOOR / len(weights)


def main():
    if ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) != 0:    # PR_SET_DUMPABLE 0: no process can read this one's memory through /proc
        raise OSError("the harness could not hide its memory from the program")
    payload = json.load(sys.stdin)
    cpu, wall, alphabet = float(payload["cpu_limit"]), float(payload["wall_limit"]), payload["alphabet"]
    index = {c: i for i, c in enumerate(alphabet)}
    fd, trainfile = tempfile.mkstemp(suffix=".json", dir="/tmp")
    with os.fdopen(fd, "w") as f:
        json.dump({"train": payload["train"], "alphabet": alphabet}, f)
    err = tempfile.TemporaryFile(mode="w+")
    child = subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "--child", "/sub/model.py", str(cpu), trainfile],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, cwd="/sub",
                             env={"PATH": "/usr/local/bin:/usr/bin:/bin"})
    deadline = time.time() + wall                 # a wall-clock backstop, for a busy machine or a program that sleeps

    def read(n):
        data = b""
        while len(data) < n:
            ready, _, _ = select.select([child.stdout], [], [], max(0.0, deadline - time.time()))
            if not ready:
                raise Stop("wall clock", None)
            chunk = os.read(child.stdout.fileno(), n - len(data))
            if not chunk:
                raise Gone
            data += chunk
        return data

    def ask(command):
        try:
            child.stdin.write(command)
            child.stdin.flush()
        except BrokenPipeError:                    # the child has stopped; what it said before that can still be read
            pass
        status, size = struct.unpack(">cI", read(5))
        if size > MOST:
            raise Stop("invalid", TAMPERED)
        return status, read(size)

    def weights(command):
        status, body = ask(command)
        if status in (b"I", b"R"):
            raise Stop("invalid" if status == b"I" else "raised", body.decode("utf-8", "replace")[:300])
        w = array("d", body) if status == b"W" and len(body) == 8 * len(alphabet) else None
        if w is None or not all(0.0 <= x < math.inf for x in w) or not any(w):
            raise Stop("invalid", TAMPERED)
        return w

    ended, bits, error, used = "returned", [], None, None
    try:
        for s in payload["stretches"]:
            w, total = weights(b"N"), 0.0
            for k, c in enumerate(s):
                total += -math.log2(probability(w, index[c]))
                if k < len(s) - 1:
                    w = weights(b"C" + bytes([index[c]]))
            bits.append(total / len(s))
        status, body = ask(b"Q")
        try:
            used = float(body) if status == b"T" else None
        except ValueError:
            pass
    except Stop as e:
        ended, error = e.args
    except Gone:
        ended = None
    try:
        child.stdin.close()
    except BrokenPipeError:
        pass
    try:
        code = child.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        child.kill()
        code = child.wait()
    if ended is None:
        ended = ("ran out of time" if code == 124 else
                 "stopped (killed, most likely for using too much memory)" if code == -9 else f"stopped (exit {code})")
    err.seek(0)
    json.dump({"ended": ended, "bits": bits if ended == "returned" else None, "error": error, "cpu": used,
               "printed": err.read(1500)}, sys.stdout)


def kind(v):
    name = type(v).__name__
    return "None" if v is None else ("an " if name[0] in "aeiou" else "a ") + name


def short(v):
    r = repr(v)
    return r if len(r) <= 20 else r[:17] + "..."


def problem(ws, n):
    """Why `ws` cannot be used as the weights of n characters, or None."""
    if not isinstance(ws, (list, tuple)):
        return f"step returned {kind(ws)}, not a list of {n} numbers"
    if len(ws) != n:
        return f"step returned {len(ws)} weights, not {n}"
    for i, w in enumerate(ws):
        if isinstance(w, bool) or not isinstance(w, (int, float)):
            return f"weight {i} is not a number ({kind(w)})"
        if w < 0:
            return f"weight {i} is negative ({short(w)})"
        if w != w or w > sys.float_info.max:      # nan, infinity, or an int too large for a float
            return f"weight {i} is not finite ({short(w)})"
    if not any(ws):
        return "every weight is zero"
    return None


def child(program, cpu, trainfile):
    """Load the program, call predictor() and answer the parent's commands under the CPU limit."""
    signal.signal(signal.SIGPROF, lambda *a: os._exit(124))
    signal.setitimer(signal.ITIMER_PROF, cpu)
    inp, out = os.fdopen(os.dup(0), "rb", buffering=0), os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)  # the program cannot read the lab's commands
    os.dup2(2, 1)                                 # the program's own prints go to stderr
    sys.stdout = sys.stderr

    def reply(status, body):
        out.write(struct.pack(">cI", status, len(body)) + body)

    try:
        with open(trainfile) as f:
            given = json.load(f)
        alphabet = given["alphabet"]
        spec = importlib.util.spec_from_file_location("model", program)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        step = mod.predictor(given["train"], list(alphabet))
        why = None if callable(step) else f"predictor returned {kind(step)}, not a function"
        while why is None:
            command = inp.read(1)
            if command == b"N":
                ws = step(None)
            elif command == b"C":
                ws = step(alphabet[inp.read(1)[0]])
            else:                                 # b"Q", or the parent has gone
                reply(b"T", str(round(time.process_time(), 2)).encode())
                break
            why = problem(ws, len(alphabet))
            if why is None:
                reply(b"W", array("d", ws).tobytes())
        if why:
            reply(b"I", why.encode())
    except BaseException as e:                    # noqa: BLE001 - an agent's program may do anything
        traceback.print_exc(limit=4)
        reply(b"R", f"{type(e).__name__}: {e}"[:300].encode())
    try:
        sys.stderr.flush()                        # os._exit would lose a last line printed without a newline
    except BaseException:                         # noqa: BLE001
        pass
    os._exit(0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2], float(sys.argv[3]), sys.argv[4])
    else:
        main()
