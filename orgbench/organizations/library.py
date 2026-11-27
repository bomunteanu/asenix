"""The library: the open board (twelve agents, three rounds of four, everything visible to all) with two changes
(plans/grokking.md, note of 2026-11-27 10:00).

1. A part of the map of one's own: the task's map of experiments is divided into one part per agent, agent k holds
   part k, and the lab refuses an experiment outside the agent's part. `board` shows the map: who holds each part
   and how many measurements each has.
2. A board that re-tests: at the end of every round the lab scores every different program again, with all the
   measurements the group holds as its data; the board shows each program at its latest such test, and the group
   ends up with the top program of the last test, loaded with all the measurements."""
from dataclasses import replace

from .open_board import OpenBoard

TEXT = """Other researchers are working on the same problem, and the group keeps its work in a library. The library holds every measurement anyone has made: `python3 lab.py data` gives you all of them, with who made each. It holds every program anyone has submitted: `board` lists the best of them, with their scores and notes, and the latest hand-over notes; `fetch ID` saves any listed program into your folder so you can read it and build on it. Look at the board before you start; the others will see your submissions and your hand-over note.

The library tests the programs itself. At the end of every round it scores every program again, the way a submission is scored, but with all the measurements the group holds by then as the program's data. The score the board shows beside a program is its latest such test, and the board says how many measurements it was made on. When all the work is done, the library tests every program once more, and the program that scores highest, with all the group's measurements as its data, is the one the group ends up with. So a program counts as a method: by how well it predicts measurements it was not shown when it has everyone's measurements to learn from, not by which measurements its author held, and not by what its author claims for it."""

HEADING = "THE MAP (the lab computes the counts)"
COLUMNS = ("part", "held by", "measurements", "home")


class Library(OpenBoard):
    name = "library"
    text = TEXT
    retests = True

    def divides(self, budget):
        return 4 * (budget.sessions // 4)                   # one part per agent of the schedule

    def assign(self, specs, history):
        return [replace(s, group=s.index, role="part") for s in specs]

    def select(self, history):
        """The top program of the last re-test (the lowest id of equals), or None."""
        rounds = [e["round"] for e in history if e["kind"] == "retested"]
        if not rounds:
            return None
        last = max(rounds)
        tests = [e for e in history if e["kind"] == "retest" and e["round"] == last]
        return max(tests, key=lambda e: (e["score"], -e["id"]))["id"] if tests else None

    def front_page(self, viewer, history):
        """The map: each part, who holds it, how many measurements it has and its home; then when the programs were
        last re-tested."""
        parts = next((e["parts"] for e in history if e["kind"] == "division"), [])
        held = {}                                           # part -> the agents holding it
        for e in history:
            if e["kind"] == "session_start":
                agents = held.setdefault(e["group"], [])
                if e["agent"] not in agents:                # a resumed session starts twice
                    agents.append(e["agent"])
        counts = [sum(e["kind"] == "experiment" and e["group"] == p["index"] for e in history) for p in parts]
        rows = [list(COLUMNS)] + [[str(p["index"] + 1) + ("*" if p["index"] == viewer.group else ""),
                                   ",".join(held.get(p["index"], [])) or "-", str(n), p["label"]] for p, n in zip(parts, counts)]
        widths = [max(len(row[c]) for row in rows) + 2 for c in range(len(COLUMNS) - 1)]
        page = [HEADING] + ["".join(cell.ljust(w) for cell, w in zip(row, widths)) + row[-1] for row in rows] + ["* your part"]
        retested = [e for e in history if e["kind"] == "retested"]
        if retested:
            last = retested[-1]
            page.append(f"Programs below carry their latest test: after round {last['round'] + 1} the library tested "
                        f"{last['programs']} programs on {last['measurements']} measurements.")
        else:
            page.append("No round has ended yet: the scores below are the tests made when each program was submitted.")
        return "\n".join(page)
