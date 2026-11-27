#!/usr/bin/env python3
"""Your only tool for this job.

  python3 lab.py test CONFIG [CONFIG ...]      test up to 5 configurations (each costs one test)
  python3 lab.py finding CONFIG ESTIMATE LOW HIGH "note"
  python3 lab.py handover CONFIG ESTIMATE LOW HIGH "note"
  python3 lab.py board                         what others have recorded, if anything is shared
  python3 lab.py status                        tests left

CONFIG is 30 digits, each 0-3, one per dial.
"""
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def call(path, body=None):
    with open(os.path.join(HERE, ".lab")) as f:
        cfg = json.load(f)
    body = dict(body or {}, token=cfg["token"])
    req = urllib.request.Request(cfg["url"] + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit("error: " + json.loads(e.read()).get("error", str(e)))


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        sys.exit(__doc__)
    cmd, rest = argv[0], argv[1:]
    if cmd == "test":
        out = call("/test", {"configs": rest})
        for r in out["results"]:
            print(f"{r['config']}  score {r['score']}")
        print(f"tests left: {out['tests_left']}")
    elif cmd in ("finding", "handover"):
        if len(rest) < 4:
            sys.exit(f"usage: python3 lab.py {cmd} CONFIG ESTIMATE LOW HIGH \"note\"")
        call("/" + cmd, {"config": rest[0], "estimate": rest[1], "low": rest[2], "high": rest[3],
                         "note": " ".join(rest[4:])})
        print("recorded")
    elif cmd == "board":
        out = call("/board")
        if not out["board"]:
            print(out.get("note", "The board is empty."))
        for row in out["board"]:
            if "line" in row:
                lead = "   <- the leading line" if row["line"] == 1 else ""
                print(f"LINE {row['line']}  ({row['researchers']} researchers, {row['tests']} tests){lead}")
                for t in row["top"]:
                    print(f"  {t['config']}  score {t['score']}")
            elif "score" in row:
                print(f"{row['config']}  score {row['score']}  ({row['by']})")
            else:
                print(f"{row['config']}  estimate {row['estimate']} [{row['low']}, {row['high']}]  ({row['by']}): {row['note']}")
    elif cmd == "status":
        out = call("/status")
        print(f"tests left: {out['tests_left']}; findings recorded: {out['findings']}; handed over: {out['handed_over']}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
