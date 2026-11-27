"""Runs inside the sandbox: loads an agent's policy and answers one decision per line.

  python -I policy_child.py POLICY.py CPU_LIMIT

The CPU limit covers everything this process does for one episode, including
importing the policy. When it is used up the process exits with code 124.
Anything the policy prints goes to stderr, never into the protocol.
"""
import importlib.util
import json
import os
import signal
import sys
import traceback


def main():
    signal.signal(signal.SIGPROF, lambda *a: os._exit(124))
    signal.setitimer(signal.ITIMER_PROF, float(sys.argv[2]))
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)                                   # the policy's own prints go to stderr
    sys.stdout = sys.stderr
    try:
        spec = importlib.util.spec_from_file_location("policy", sys.argv[1])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        choose = mod.choose
    except BaseException:                           # noqa: BLE001
        traceback.print_exc(limit=4)
        os._exit(3)
    shown = 0
    for line in sys.stdin:
        state = json.loads(line)
        try:
            pick = choose(state)
            if pick is not None and not isinstance(pick, int):
                raise TypeError(f"choose() must return a job id (int) or None, got {type(pick).__name__}")
        except Exception:                           # noqa: BLE001
            if shown < 2:
                traceback.print_exc(limit=4)
                shown += 1
            pick = "error"
        out.write(json.dumps(pick) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
