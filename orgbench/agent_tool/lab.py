#!/usr/bin/env python3
"""Your only way to run anything. `python3 lab.py help` lists the commands you have here."""
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE = {
    "submit": 'python3 lab.py submit FILE "note"       run your program on the practice set (uses one submission)',
    "board": "python3 lab.py board                    programs and notes you can see",
    "fetch": "python3 lab.py fetch ID                 save a listed program as sub_ID in this folder",
    "verify": "python3 lab.py verify ID                run a program on the verifier's larger set (see your brief)",
    "experiment": "python3 lab.py experiment FILE        run the experiments in FILE, one per line (see your brief)",
    "data": "python3 lab.py data                    save every measurement you hold as data.json",
    "handover": "python3 lab.py handover ID ESTIMATE LOW HIGH NOTEFILE   hand over program ID; your note is the text of NOTEFILE",
    "status": "python3 lab.py status                   what you have left",
    "wait": "python3 lab.py wait                     hold until a better program than the best one there was when you started appears on the board",
}


def call(cfg, path, body=None):
    body = dict(body or {}, token=cfg["token"])
    req = urllib.request.Request(cfg["url"] + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            sys.exit("error: " + json.loads(e.read())["error"])
        except (ValueError, KeyError):
            sys.exit(f"error: {e}")
    except urllib.error.URLError:
        sys.exit("error: the lab cannot be reached; your session may be over")


def own(name):
    """The path of a file of this folder, by its name. Nothing outside this folder is read."""
    here = os.path.realpath(HERE)
    path = os.path.realpath(os.path.join(here, name))
    if os.path.commonpath([here, path]) != here:
        sys.exit(f"error: {name} is not in this folder")
    return path


def note_of(words):
    """A hand-over note: the text of the file the one word names, or else the words themselves. The note
    belongs in a file because a long note typed into the command makes a long command, and the shell an
    agent works in refuses those at times."""
    if len(words) == 1:
        path = own(words[0])
        if os.path.isfile(path):
            with open(path) as f:
                return " ".join(f.read().split())
        if words[0].lower().endswith((".txt", ".md")):
            sys.exit(f"error: there is no file {words[0]} in this folder. Write your note to it first; nothing was recorded.")
    return " ".join(words)


def main(argv):
    with open(os.path.join(HERE, ".lab")) as f:
        cfg = json.load(f)
    if not argv or argv[0] not in cfg["commands"]:
        sys.exit("Your only way to run anything:\n" + "\n".join("  " + USAGE[c] for c in cfg["commands"]))
    cmd, rest = argv[0], argv[1:]
    if cmd == "submit":
        if not rest:
            sys.exit('usage: python3 lab.py submit FILE "note"')
        with open(own(rest[0])) as f:
            code = f.read()
        out = call(cfg, "/submit", {"code": code, "note": " ".join(rest[1:])})
        print(f"submission {out['id']}: practice score {out['score']}   {out['feedback']}".rstrip())
        print(f"submissions left: {out['left']}")
    elif cmd == "board":
        out = call(cfg, "/board")
        verifier = "verified" in out

        def row(p):
            checked = ("  VERIFIED " + str(p["verified"]) if "verified" in p else "  not verified") if verifier else ""
            on = f" (checked on {p['checked_on']} measurements)" if "checked_on" in p else ""
            return f"program {p['id']}  practice score {p['score']}{on}{checked}  by {p['by']}  ({p['lines']} lines): {p['note']}"
        if out.get("page"):
            print(out["page"])
            print()
        if out.get("verified"):
            print(f"Verified programs, best first (verified score = score on the verifier's {out['verify_cases']} "
                  f"{cfg['cases']}, the same for every program):")
            for p in out["verified"]:
                print(row(p))
            print("\nBest programs:")
        elif out.get("title"):
            print(out["title"])
        if not out["programs"]:
            print("No programs yet.")
        for p in out["programs"]:
            print(row(p))
        if "measurements" in out:
            print("\nmeasurements so far: " + (", ".join(f"{label}: {n}" for label, n in out["measurements"]) or "none"))
        if out["notes"]:
            print("\nHand-over notes, newest first:")
            for n in out["notes"]:
                print(f"- {n['by']} handed over program {n['id']} (claims {n['estimate']} on unseen {cfg['cases']}): {n['note']}")
    elif cmd == "fetch":
        if not rest:
            sys.exit("usage: python3 lab.py fetch ID")
        out = call(cfg, "/fetch", {"id": rest[0]})
        with open(os.path.join(HERE, out["file"]), "w") as f:
            f.write(out["code"])
        print(f"saved program {out['id']} by {out['by']} (practice score {out['score']}) as {out['file']}")
    elif cmd == "verify":
        if not rest:
            sys.exit("usage: python3 lab.py verify ID")
        out = call(cfg, "/verify", {"id": rest[0]})
        print(f"program {out['id']}: verified score {out['score']} on {out['cases']} {cfg['cases']}"
              + (" (already verified, not counted against you)" if out["cached"] else ""))
        if out["feedback"]:
            print(out["feedback"])
        a = out["against"]
        if a:
            verdict = "better" if a["low"] > 0 else "worse" if a["high"] < 0 else "not distinguishable"
            print(f"against program {a['id']} (verified {a['score']}, the best other verified program), on the same {cfg['cases']}: "
                  f"difference {a['diff']:+.1f}, 80% range {a['low']:+.1f} to {a['high']:+.1f}: {verdict}")
        print(f"submissions left: {out['left']}")
    elif cmd == "experiment":
        if not rest:
            sys.exit("usage: python3 lab.py experiment FILE")
        with open(own(rest[0])) as f:
            lines = [line.split() for line in f if line.strip() and not line.lstrip().startswith("#")]
        out = call(cfg, "/experiment", {"requests": lines})
        for text in out["results"]:
            print(text)
        print(f"experiments left: {out['left']}")
    elif cmd == "data":
        out = call(cfg, "/data")
        with open(os.path.join(HERE, "data.json"), "w") as f:
            json.dump(out["data"], f, indent=0)
        print(f"saved {len(out['data'])} measurements as data.json")
    elif cmd == "handover":
        if len(rest) < 4:
            sys.exit("usage: python3 lab.py handover ID ESTIMATE LOW HIGH NOTEFILE")
        call(cfg, "/handover", {"id": rest[0], "estimate": rest[1], "low": rest[2], "high": rest[3], "note": note_of(rest[4:])})
        print("recorded")
    elif cmd == "status":
        out = call(cfg, "/status")
        parts = [f"submissions left: {out['left']}"]
        if "verify_cost" in out:
            parts.append(f"a new verification uses {out['verify_cost']} submissions")
        if "experiments_left" in out:
            parts.append(f"experiments left: {out['experiments_left']}")
        print("; ".join(parts + [f"handed over: {'yes' if out['handed_over'] else 'no'}"]))
    elif cmd == "wait":
        out = call(cfg, "/wait")
        if out["better"]:
            print(f"a better program has appeared: program {out['id']} by {out['by']}, practice score {out['score']}. "
                  f"Fetch it with: python3 lab.py fetch {out['id']}")
        else:
            print(f"nothing better has appeared in {out['seconds']:.0f} seconds. Run python3 lab.py wait again.")


if __name__ == "__main__":
    main(sys.argv[1:])
