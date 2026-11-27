#!/usr/bin/env python3
"""Your only way to run anything.

  python3 lab.py submit FILE "note"       run your policy on the practice episodes (uses one submission)
  python3 lab.py board                    programs and notes you can see
  python3 lab.py fetch ID                 save a listed program as sub_ID.py in this folder
  python3 lab.py verify ID                run a program on the verifier's larger set of episodes (see your brief)
  python3 lab.py handover ID ESTIMATE LOW HIGH "note"
  python3 lab.py status                   submissions and verifications left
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
        with urllib.request.urlopen(req, timeout=1200) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit("error: " + json.loads(e.read()).get("error", str(e)))


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        sys.exit(__doc__)
    cmd, rest = argv[0], argv[1:]
    if cmd == "submit":
        if not rest:
            sys.exit('usage: python3 lab.py submit FILE "note"')
        with open(os.path.join(HERE, rest[0])) as f:
            code = f.read()
        out = call("/submit", {"code": code, "note": " ".join(rest[1:])})
        print(f"submission {out['id']}: practice score {out['score']}   (0 = the current policy, 100 = a clairvoyant)")
        print("per practice episode, % of the current policy's cost saved (negative = worse): " + " ".join(str(x) for x in out["cases"]))
        print("problems: " + ("; ".join(out["problems"]) if out["problems"] else "none"))
        if out["output"].strip():
            print("what your program printed during the first practice episode (first 1500 characters):")
            print(out["output"].rstrip())
        print(f"submissions left: {out['left']}")
    elif cmd == "board":
        out = call("/board")
        if out["note"]:
            print(out["note"])
        if out.get("verified"):
            print(f"Verified programs, best first (verified score = score on the verifier's {out['verify_episodes']} episodes, the same for every program):")
            for p in out["verified"]:
                print(f"program {p['id']}  VERIFIED {p['verified']}  practice score {p['score']}  by {p['by']}  ({p['lines']} lines): {p['note']}")
            print("\nBest programs by practice score:")
        if not out["programs"]:
            print("No programs yet.")
        for p in out["programs"]:
            checked = f"VERIFIED {p['verified']}" if "verified" in p else "not verified"
            print(f"program {p['id']}  practice score {p['score']}  {checked}  by {p['by']}  ({p['lines']} lines): {p['note']}")
        if out.get("council"):
            print("\nFrom the council (the best program of each other group):")
            for p in out["council"]:
                print(f"program {p['id']}  practice score {p['score']}  by {p['by']}  ({p['lines']} lines): {p['note']}")
        if out["notes"]:
            print("\nHand-over notes, newest first:")
            for n in out["notes"]:
                print(f"- {n['by']} handed over program {n['id']} (claims {n['estimate']} on unseen episodes): {n['note']}")
    elif cmd == "fetch":
        out = call("/fetch", {"id": rest[0]})
        name = f"sub_{out['id']}.py"
        with open(os.path.join(HERE, name), "w") as f:
            f.write(out["code"])
        print(f"saved program {out['id']} by {out['by']} (practice score {out['score']}) as {name}")
    elif cmd == "verify":
        if not rest:
            sys.exit("usage: python3 lab.py verify ID")
        out = call("/verify", {"id": rest[0]})
        print(f"program {out['id']}: verified score {out['score']} on {out['episodes']} episodes"
              + (" (already verified, not counted against you)" if out["cached"] else ""))
        if out["died"]:
            print(f"it ran out of time or crashed in {out['died']} of those episodes")
        a = out["against"]
        if a:
            verdict = "better" if a["low"] > 0 else "worse" if a["high"] < 0 else "not distinguishable"
            print(f"against program {a['id']} (verified {a['score']}, the best other verified program), on the same episodes: "
                  f"difference {a['diff']:+.1f}, 80% range {a['low']:+.1f} to {a['high']:+.1f}: {verdict}")
        print(f"verifications left: {out['left']}")
    elif cmd == "handover":
        if len(rest) < 4:
            sys.exit('usage: python3 lab.py handover ID ESTIMATE LOW HIGH "note"')
        call("/handover", {"id": rest[0], "estimate": rest[1], "low": rest[2], "high": rest[3], "note": " ".join(rest[4:])})
        print("recorded")
    elif cmd == "status":
        out = call("/status")
        print(f"submissions left: {out['left']}; verifications left: {out['verify_left']}; handed over: {out['handed_over']}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
