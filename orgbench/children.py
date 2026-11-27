"""Every child process orgbench starts goes through `run`, so that `stop_all` can stop them all.

Each child gets its own process group, so stopping it also stops whatever it
started (an agent's shell commands, for instance). A Docker client can be given
an `on_kill` command, because killing the client does not stop its container.
After `stop_all` no new child can start: a run being shut down stays down.
"""
import os
import signal
import subprocess
import threading


class Stopped(Exception):
    """Raised when a child is refused or was killed because orgbench is shutting down."""


_lock = threading.Lock()
_running = {}                 # Popen -> command that finishes killing it, or None
_stopping = threading.Event()


def run(cmd, *, cwd=None, env=None, input=None, timeout=None, on_kill=None):
    """Run `cmd` to completion. Returns (exit code, stdout, stderr); the exit code is None if it timed out."""
    with _lock:
        if _stopping.is_set():
            raise Stopped("orgbench is shutting down")
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, text=True, start_new_session=True,
                                stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        _running[proc] = on_kill
    try:
        try:
            out, err = proc.communicate(input, timeout=timeout)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            _kill(proc, on_kill)
            out, err = proc.communicate()
            code = None
    finally:
        with _lock:
            _running.pop(proc, None)
    if _stopping.is_set():
        raise Stopped("orgbench is shutting down")
    return code, out, err


def pause(seconds):
    """Sleep, but wake up and raise Stopped as soon as `stop_all` is called."""
    if _stopping.wait(seconds):
        raise Stopped("orgbench is shutting down")


def stop_all():
    """Kill every running child and refuse new ones. Safe to call more than once."""
    with _lock:
        _stopping.set()
        procs = list(_running.items())
    threads = [threading.Thread(target=_kill, args=p) for p in procs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def _kill(proc, on_kill):
    """SIGTERM to the child's whole group, up to five seconds' grace, SIGKILL to whatever is left, then `on_kill`."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            pass
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    if on_kill:
        try:
            subprocess.run(on_kill, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            pass
