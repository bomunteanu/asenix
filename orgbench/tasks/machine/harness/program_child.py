"""Runs inside the sandbox: loads an agent's predictor and answers one line per setting.

  python -I program_child.py PROGRAM.py CPU_LIMIT    (settings, a JSON list, on stdin)

The CPU limit covers everything: loading the program and every prediction. When it is
used up the process exits with code 124. Anything the program prints goes to stderr,
never into the answers. A prediction that raises is answered with null.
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
    settings = json.load(sys.stdin)
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)                                   # the program's own prints go to stderr
    sys.stdout = sys.stderr
    try:
        spec = importlib.util.spec_from_file_location("predictor", sys.argv[1])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        predict = mod.predict
    except BaseException:                           # noqa: BLE001
        traceback.print_exc(limit=4)
        os._exit(3)
    shown = 0
    for x in settings:
        try:
            p = predict(dict(x))
            line = json.dumps(p if isinstance(p, (int, float)) else list(p))
        except Exception:                           # noqa: BLE001
            if shown < 2:
                traceback.print_exc(limit=4)
                shown += 1
            line = "null"
        out.write(line + "\n")
        out.flush()
    out.close()


if __name__ == "__main__":
    main()
