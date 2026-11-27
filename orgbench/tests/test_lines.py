import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from dataclasses import asdict

from orgbench import agents
from orgbench.lab_server import Lab, serve
from orgbench.organization import AgentSpec, Budget
from orgbench.organizations import ORGANIZATIONS, counts
from orgbench.organizations.lines import DEVELOPER, FOUNDER, SCOUT, TESTER, Lines, letter, lines
from orgbench.organizations.open_board import OpenBoard
from orgbench.organizations.open_board_plus import PLUS, OpenBoardPlus
from orgbench.record import Record, read
from orgbench.runner import _assigned, run_colony
from orgbench.tasks.sequences import Sequences
from orgbench.tests.stub import StubTask, program
from orgbench.tests.test_workshop import docker_ready

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent_tool", "lab.py")
NEW = "(new: first in turn for another researcher)"


def start(agent, rnd, group, role):
    return {"kind": "session_start", "agent": agent, "round": rnd, "group": group, "role": role}


def sub(sid, agent, group, practice, note="a note"):
    return {"kind": "submission", "id": sid, "agent": agent, "group": group, "practice": practice, "note": note,
            "sha": f"sha{sid}"}


def handover(agent, group, sid, note):
    return {"kind": "handover", "agent": agent, "group": group, "id": sid, "estimate": 0.0, "note": note}


def founders(scores=(10.0, 30.0, 20.0, 5.0)):
    """Round 0: four founders a0..a3 on lines 0..3, one program each (ids 1..4)."""
    return ([start(f"a{g}", 0, g, "founder") for g in range(4)]
            + [sub(g + 1, f"a{g}", g, s, f"line {g} first program") for g, s in enumerate(scores)])


def after_two_rounds():
    """Founders, then round 1 with a new best (35 on line 1): line 0 improved twice, lines 2 and 3 did
    not improve, line 4 is a scout's new line. Line 0's founder handed over with its idea."""
    return founders() + [
        handover("a0", 0, 1, "Tabu search among symmetric sequences. Then I tried more"),
        start("a4", 1, 1, "developer"), start("a5", 1, 4, "scout"), start("a6", 1, 0, "tester"),
        start("a7", 1, 2, "tester"), start("a8", 1, 3, "tester"),
        sub(5, "a4", 1, 35.0), sub(6, "a5", 4, 2.0), sub(7, "a6", 0, 15.0), sub(8, "a6", 0, 16.0),
        sub(9, "a7", 2, 19.0), sub(10, "a8", 3, 4.0)]


class CountsTest(unittest.TestCase):
    def test_an_empty_record(self):
        self.assertEqual(counts.overall([]), {"improved": 0, "longest": None, "current": 0, "programs": 0, "best": None,
                                              "best_id": None})
        self.assertEqual(counts.sentence([]), "Nothing has been submitted yet.")
        self.assertEqual(counts.rounds_of([]), {})

    def test_one_program(self):
        self.assertEqual(counts.overall([sub(4, "a0", 0, 7.0)]),
                         {"improved": 0, "longest": None, "current": 0, "programs": 1, "best": 7.0, "best_id": 4})
        self.assertEqual(counts.sentence([sub(4, "a0", 0, 7.0)]),
                         "The group's best score has improved 0 times. The current wait since the best was set is 0 programs.")

    def test_many_programs_in_id_order(self):
        scores = [5, 3, 7, 7, 6, 9, 1, 2]                   # records at ids 1, 3, 6
        subs = [sub(i + 1, "a0", 0, float(s)) for i, s in enumerate(scores)][::-1]
        self.assertEqual(counts.overall(subs), {"improved": 2, "longest": 2, "current": 2, "programs": 8, "best": 9.0,
                                                "best_id": 6})
        self.assertEqual(counts.sentence(subs), "The group's best score has improved 2 times. The longest wait between "
                                                "two improvements was 2 programs; the current wait is 2.")

    def test_singular_and_plural(self):
        def say(*scores):
            return counts.sentence([sub(i + 1, "a0", 0, float(s)) for i, s in enumerate(scores)])
        self.assertEqual(say(5, 7), "The group's best score has improved 1 time. The longest wait between two "
                                    "improvements was 0 programs; the current wait is 0.")
        self.assertEqual(say(5, 3, 7), "The group's best score has improved 1 time. The longest wait between two "
                                       "improvements was 1 program; the current wait is 0.")
        self.assertEqual(say(5, 4), "The group's best score has improved 0 times. The current wait since the best "
                                    "was set is 1 program.")
        self.assertEqual(counts.overall([sub(1, "a0", 0, 5.0), sub(2, "a1", 0, 5.0)])["best_id"], 1)   # a tie is no record

    def test_rounds_of(self):
        self.assertEqual(counts.rounds_of(after_two_rounds())["a6"], 1)
        self.assertEqual(counts.rounds_of(after_two_rounds())["a0"], 0)


class LinesTest(unittest.TestCase):
    def test_letters(self):
        self.assertEqual([letter(g) for g in (0, 1, 25, 26, 27, 51, 52, 701, 702)],
                         ["A", "B", "Z", "AA", "AB", "AZ", "BA", "ZZ", "AAA"])

    def test_the_counts_of_each_line(self):
        history = after_two_rounds() + [start("a4", 1, 1, "developer")]     # a resumed session starts twice
        table = {line["group"]: line for line in lines(history)}
        self.assertEqual(sorted(table), [0, 1, 2, 3, 4])
        a, b, e = table[0], table[1], table[4]
        self.assertEqual((a["letter"], a["agents"], a["roles"], a["sessions"], a["new"]),
                         ("A", ["a0", "a6"], ["founder", "tester"], 2, False))
        self.assertEqual([s["id"] for s in a["subs"]], [1, 7, 8])
        self.assertEqual((a["gains"], a["last10"], a["window"], a["since"], a["best"], a["best_id"], a["last_session_improved"]),
                         ([False, True, True], 2, 3, 0, 16.0, 8, True))
        self.assertEqual((b["agents"], b["gains"], b["since"], b["last_session_improved"]), (["a1", "a4"], [False, True], 0, True))
        c = table[2]
        self.assertEqual((c["gains"], c["last10"], c["since"], c["best"], c["best_id"], c["last_session_improved"]),
                         ([False, False], 0, 1, 20.0, 3, False))
        self.assertEqual((e["new"], e["sessions"], e["count"], e["gains"], e["last_session_improved"]), (True, 1, 1, [False], False))

    def test_the_window_and_the_wait_on_a_long_line(self):
        scores = [1, 2, 3] + [0] * 12 + [4, 0]                # gains at programs 2, 3 and 16 of 17
        history = [start("a0", 0, 0, "founder")] + [sub(i + 1, "a0", 0, float(s)) for i, s in enumerate(scores)]
        line = lines(history)[0]
        self.assertEqual((line["count"], line["last10"], line["window"], line["since"], line["best_id"]), (17, 1, 10, 1, 16))
        empty = lines([start("a0", 0, 0, "founder")])[0]
        self.assertEqual((empty["count"], empty["best"], empty["best_id"], empty["last10"], empty["window"], empty["since"]),
                         (0, None, None, 0, 0, 0))
        self.assertEqual(lines([]), [])

    def test_where_the_idea_comes_from(self):
        history = after_two_rounds()
        table = {line["group"]: line for line in lines(history)}
        self.assertEqual(table[0]["idea"], "Tabu search among symmetric sequences")       # the founder's hand-over
        self.assertEqual(table[1]["idea"], "line 1 first program")                         # no hand-over: the first program's note
        later = history + [handover("a4", 1, 5, "Not the founder. So not the idea")]
        self.assertEqual(lines(later)[1]["idea"], "line 1 first program")                  # only the first agent's note counts
        nothing = [start("a0", 0, 0, "founder"), start("a1", 0, 1, "founder"), sub(1, "a1", 1, 3.0, "")]
        self.assertEqual([line["idea"] for line in lines(nothing)], ["(no description yet)", "(no description yet)"])
        cases = {"Annealing with restarts.\nThen more": "Annealing with restarts", "One sentence only.": "One sentence only",
                 "x" * 200: "x" * 160, "Version 2.5 of the idea. Then": "Version 2.5 of the idea"}
        for note, idea in cases.items():
            self.assertEqual(lines([start("a0", 0, 0, "founder"), handover("a0", 0, 1, note)])[0]["idea"], idea, note)
        self.assertEqual(lines([start("a0", 0, 0, "founder"), sub(1, "a0", 0, 1.0, "y" * 200)])[0]["idea"], "y" * 90)

    def test_only_visible_entries_are_counted(self):
        table = lines(after_two_rounds(), lambda e: e["group"] == 0)
        self.assertEqual([line["count"] for line in table], [3, 0, 0, 0, 0])
        self.assertEqual(table[1]["idea"], "(no description yet)")


class AssignTest(unittest.TestCase):
    def setUp(self):
        self.org = Lines()

    def specs(self, first, n=4):
        return [AgentSpec(i, units=1 + (i % 2)) for i in range(first, first + n)]

    def check_untouched(self, specs, got):
        self.assertEqual([(s.index, s.units) for s in got], [(s.index, s.units) for s in specs])
        for s in got:
            self.assertNotIn("{", s.brief)
            self.assertNotIn("}", s.brief)
            self.assertTrue(s.brief)

    def test_the_first_round_founds_four_lines(self):
        specs = self.specs(0)
        got = self.org.assign(list(specs), [])
        self.check_untouched(specs, got)
        self.assertEqual([(s.group, s.role, s.brief) for s in got], [(g, "founder", FOUNDER) for g in range(4)])

    def test_a_normal_round(self):
        specs = self.specs(4)
        got = self.org.assign(list(specs), founders())
        self.check_untouched(specs, got)
        # leader B (30); one scout on a new line 4; then the new lines in group order: A, C (D waits)
        self.assertEqual([(s.group, s.role) for s in got], [(1, "developer"), (4, "scout"), (0, "developer"), (2, "developer")])
        self.assertEqual(got[0].brief, DEVELOPER.format(line="B (line 1 first program)", record="It has one program so far."))
        self.assertEqual(got[1].brief, SCOUT.format(letter="E"))
        self.assertEqual(got[0], self.org.assign(list(specs), founders())[0])

    def test_after_a_stall_a_new_lines_second_agent_comes_before_a_second_scout(self):
        history = founders() + [start("a4", 1, 1, "developer"), start("a5", 1, 4, "scout"), start("a6", 1, 0, "developer"),
                                start("a7", 1, 2, "developer"),
                                sub(5, "a4", 1, 25.0), sub(6, "a5", 4, 1.0), sub(7, "a6", 0, 15.0), sub(8, "a7", 2, 18.0)]
        specs = self.specs(8)
        got = self.org.assign(list(specs), history)
        self.check_untouched(specs, got)
        # no new best in round 1; leader B went one program without improving in its last session: a tester.
        # Two new lines wait (D, never revisited, and the scout's E): they take both places, so one scout only
        self.assertEqual([(s.group, s.role) for s in got], [(1, "tester"), (5, "scout"), (3, "developer"), (4, "developer")])
        self.assertEqual(got[0].brief, TESTER.format(line="B (line 1 first program)", wait="1 program"))
        self.assertEqual(got[1].brief, SCOUT.format(letter="F"))
        self.assertEqual(got[3].brief, DEVELOPER.format(line="E (a note)", record="It has one program so far."))

    def test_after_a_stall_a_second_scout_goes_out_when_no_new_line_waits_for_the_place(self):
        history = [dict(e, practice=25.0) if e.get("id") == 5 else e for e in after_two_rounds()]    # round 1 set no new best
        specs = self.specs(9)
        got = self.org.assign(list(specs), history)
        self.check_untouched(specs, got)
        # one new line waits (the scout's E); the place an older line would have had goes to a second scout
        self.assertEqual([(s.group, s.role) for s in got], [(1, "tester"), (5, "scout"), (6, "scout"), (4, "developer")])
        self.assertEqual([got[1].brief, got[2].brief], [SCOUT.format(letter="F"), SCOUT.format(letter="G")])
        calm = self.org.assign(list(specs), after_two_rounds())                                     # without the stall: an older line
        self.assertEqual([(s.group, s.role) for s in calm], [(1, "developer"), (5, "scout"), (4, "developer"), (0, "developer")])

    def test_a_line_nobody_ran_a_program_on_since_its_last_gain_is_developed_not_tested(self):
        history = after_two_rounds() + [start("a9", 2, 0, "developer")]          # a9 was sent to line A and ran nothing
        line = next(x for x in lines(history) if x["group"] == 0)
        self.assertEqual((line["new"], line["last_session_improved"], line["since"]), (False, False, 0))
        got = self.org.assign(self.specs(12, n=6), history)
        self.assertEqual({s.group: s.role for s in got}[0], "developer")
        self.assertIn("It improved in 2 of its last 3 programs.", next(s.brief for s in got if s.group == 0))

    def test_testers_developers_and_the_order_of_old_lines(self):
        history = after_two_rounds()
        specs = self.specs(9, n=6)
        got = self.org.assign(list(specs), history)
        self.check_untouched(specs, got)
        # leader B improved in its last session; scout on line 5; new line E first; then A (2 of its last 3
        # improved), then C and D (none improved), C before D on its best; C and D did not improve: testers
        self.assertEqual([(s.group, s.role) for s in got],
                         [(1, "developer"), (5, "scout"), (4, "developer"), (0, "developer"), (2, "tester"), (3, "tester")])
        self.assertEqual(got[3].brief, DEVELOPER.format(line="A (Tabu search among symmetric sequences)", record="It improved in 2 of its last 3 programs."))
        self.assertEqual(got[4].brief, TESTER.format(line="C (line 2 first program)", wait="1 program"))
        self.assertEqual(got, self.org.assign(list(specs), history))                       # the same when called twice
        four = self.org.assign(self.specs(9), history)
        self.assertEqual([(s.group, s.role) for s in four], [(1, "developer"), (5, "scout"), (4, "developer"), (0, "developer")])

    def test_slots_no_line_waits_for_become_scouts(self):
        got = self.org.assign(self.specs(9, n=8), after_two_rounds())     # six slots, four lines waiting
        self.assertEqual([(s.group, s.role) for s in got],
                         [(1, "developer"), (5, "scout"), (6, "scout"), (7, "scout"), (4, "developer"), (0, "developer"),
                          (2, "tester"), (3, "tester")])
        alone = self.org.assign(self.specs(9, n=1), after_two_rounds())
        self.assertEqual([(s.group, s.role) for s in alone], [(1, "developer")])

    def test_with_no_programs_the_first_line_leads(self):
        history = [start(f"a{g}", 0, g, "founder") for g in range(4)]
        got = self.org.assign(self.specs(4), history)
        self.assertEqual([(s.group, s.role) for s in got], [(0, "developer"), (4, "scout"), (1, "developer"), (2, "developer")])


class VisibilityTest(unittest.TestCase):
    def setUp(self):
        self.org = Lines()
        self.history = after_two_rounds()
        self.entries = [e for e in self.history if e["kind"] in ("submission", "handover")]

    def test_a_founder_sees_and_lists_only_its_line(self):
        founder = AgentSpec(0, group=0, role="founder")
        self.assertEqual({e["group"] for e in self.entries if self.org.can_see(founder, e, self.history)}, {0})
        self.assertEqual({e["group"] for e in self.entries if self.org.lists(founder, e, self.history)}, {0})

    def test_there_are_walls_between_lines_for_every_job(self):
        for role in ("developer", "tester", "scout"):
            agent = AgentSpec(9, group=2, role=role)
            self.assertEqual({e["group"] for e in self.entries if self.org.can_see(agent, e, self.history)}, {2}, role)
            self.assertEqual({e["group"] for e in self.entries if self.org.lists(agent, e, self.history)}, {2}, role)

    def test_the_page_still_covers_every_line_for_those_behind_the_walls(self):
        page = self.org.front_page(AgentSpec(9, group=2, role="developer"), self.history)
        for name in ("A ", "B ", "C*", "D ", "E "):
            self.assertIn("\n" + name, page)
        self.assertIn("The group's best score has improved", page)

    def test_programs_are_ranked_oldest_first(self):
        subs = [e for e in self.history if e["kind"] == "submission"]
        self.assertEqual([e["id"] for e in self.org.rank(subs[::-1], self.history)], list(range(1, 11)))


def columns(row):
    return re.split(r"\s{2,}", row)


class FrontPageTest(unittest.TestCase):
    def setUp(self):
        self.org = Lines()
        self.history = after_two_rounds() + [start("a9", 2, 1, "developer"), start("a10", 2, 5, "scout")]

    def test_every_line_with_its_counts(self):
        page = self.org.front_page(AgentSpec(11, group=0, role="developer"), self.history).splitlines()
        self.assertEqual(page[0], "LINES (each is one way of attacking the problem; the lab computes the counts)")
        self.assertEqual(columns(page[1]), ["line", "best score", "best program", "programs", "improved, of last 10",
                                            "programs since last improvement", "idea, in its founder's words"])
        rows = page[2:8]
        self.assertEqual([columns(r)[0] for r in rows], ["B", "C", "A*", "D", "E", "F"])      # best first, none last
        self.assertEqual(columns(rows[0]), ["B", "35.0", "5", "2", "1", "0", "line 1 first program"])
        self.assertEqual(columns(rows[2]), ["A*", "16.0", "8", "3", "2", "0", "Tabu search among symmetric sequences"])
        self.assertEqual(columns(rows[1]), ["C", "20.0", "3", "2", "0", "1", "line 2 first program"])
        self.assertEqual(columns(rows[4]), ["E", "2.0", "6", "1", "0", "0", "a note", NEW])
        self.assertEqual(columns(rows[5]), ["F", "-", "-", "0", "-", "-", "(no description yet)", NEW])

        def starts(row):
            return [m.start() for m in re.finditer(r"\S+(?: \S+)*", row)][:7]
        self.assertTrue(all(starts(r) == starts(page[1]) for r in rows))                  # the columns line up
        subs = [e for e in self.history if e["kind"] == "submission"]
        self.assertEqual(page[8:], ["* your line", counts.sentence(subs),
                                    "So far: 6 lines opened, 3 stalls tested, 1 of them broken."])

    def test_the_viewers_own_new_line_is_not_marked(self):
        page = self.org.front_page(AgentSpec(10, group=5, role="scout"), self.history)
        own = next(r for r in page.splitlines() if r.startswith("F*"))
        self.assertNotIn(NEW, own)
        self.assertIn(NEW, next(r for r in page.splitlines() if r.startswith("E ")))

    def test_singular_counts(self):
        history = founders() + [start("a4", 1, 1, "tester"), sub(5, "a4", 1, 31.0)]
        page = self.org.front_page(AgentSpec(4, group=1, role="tester"), history)
        self.assertIn("So far: 4 lines opened, 1 stall tested, 1 of them broken.", page)

    def test_a_founder_sees_only_its_own_row(self):
        page = self.org.front_page(AgentSpec(2, group=2, role="founder"), founders() + [handover("a0", 0, 1, "Secret idea.")])
        lines_ = page.splitlines()
        self.assertEqual(len(lines_), 4)
        self.assertEqual(columns(lines_[2]), ["C*", "20.0", "3", "1", "0", "0", "line 2 first program"])
        self.assertEqual(lines_[3], "* your line")
        self.assertNotIn("Secret", page)


class OpenBoardPlusTest(unittest.TestCase):
    def test_the_text_adds_two_paragraphs(self):
        org = OpenBoardPlus()
        self.assertEqual(org.text, OpenBoard.text + "\n\n" + PLUS)
        self.assertIn("The counts on the board are facts. The notes are opinions. A program that has gone unbeaten", org.text)
        self.assertIn("Use your submissions: a program that fails to beat the best still tells the group something.", org.text)
        self.assertEqual(len(PLUS.split("\n\n")), 2)

    def test_the_front_page(self):
        subs = [sub(1, "a0", None, 5.0), sub(2, "a1", None, 7.0), sub(3, "a2", None, 6.0)]
        self.assertEqual(OpenBoardPlus().front_page(AgentSpec(5), subs),
                         "The group's best score has improved 1 time. The longest wait between two improvements was "
                         "0 programs; the current wait is 1. Programs tried so far: 3.")
        self.assertEqual(OpenBoardPlus().front_page(AgentSpec(0), []), "Nothing has been submitted yet. Programs tried so far: 0.")

    def test_everything_else_is_the_open_board(self):
        plus, board = OpenBoardPlus(), OpenBoard()
        self.assertEqual([[asdict(s) for s in r] for r in plus.schedule(Budget())],
                         [[asdict(s) for s in r] for r in board.schedule(Budget())])
        history = after_two_rounds()
        viewer = AgentSpec(5)
        for e in history:
            if e["kind"] in ("submission", "handover"):
                self.assertEqual(plus.can_see(viewer, e, history), board.can_see(viewer, e, history))
                self.assertEqual(plus.lists(viewer, e, history), board.lists(viewer, e, history))
        specs = board.schedule(Budget())[1]
        self.assertEqual(plus.assign(list(specs), history), specs)
        self.assertEqual((plus.board_title, plus.board_rows, plus.note_rows, plus.verifier), ("", 8, 8, False))
        self.assertEqual(plus.select(history), board.select(history))


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask()
        self.record = None

    def tearDown(self):
        self.record.close()
        self.dir.cleanup()

    def open(self, org):
        self.record = Record(os.path.join(self.dir.name, "record.jsonl"))
        self.lab = Lab(self.task, self.task.build_world(1), org, self.record, self.dir.name)

    def agent(self, spec):
        return self.lab.agents[self.lab.admit(spec, self.task.limits, {})]

    def test_a_lines_developer_sees_its_whole_line_under_the_page(self):
        self.open(Lines())
        a0, a1 = AgentSpec(0, group=0, role="founder"), AgentSpec(1, group=1, role="founder")
        dev = AgentSpec(4, group=0, role="developer")
        for spec, r in ((a0, 0), (a1, 0), (dev, 1)):
            self.record.append({"kind": "session_start", "agent": spec.name, "round": r, "group": spec.group, "role": spec.role})
        f0, f1 = self.agent(a0), self.agent(a1)
        self.lab.submit(f1, program(50), "line B's only program")
        for k in range(9):
            self.lab.submit(f0, program(k), f"try {k}")
        self.lab.submit(f0, program(0), "try 0 again")                                # the same program run again is one more attempt
        self.lab.handover(f0, {"id": 11, "estimate": 9, "low": 8, "high": 10, "note": "Counting up. It works"})
        self.lab.handover(f1, {"id": 1, "estimate": 50, "low": 49, "high": 51, "note": "Line B."})
        out = self.lab.board(self.agent(dev))
        self.assertEqual(out["title"], "Your line's programs, oldest first:")
        self.assertEqual([p["id"] for p in out["programs"]], list(range(2, 12)))      # all ten, oldest first, the repeat too
        self.assertEqual([n["by"] for n in out["notes"]], ["a0"])
        self.assertIn("Counting up", out["page"])
        self.assertIn("\nB     50.0", out["page"])                                       # every line is on the page
        self.assertEqual(self.lab.fetch(self.agent(dev), 2)["id"], 2)                 # its own line's programs can be fetched
        for other in (self.agent(dev), f0):                                            # another line's cannot: walls
            with self.assertRaisesRegex(ValueError, "no submission 1 you can see"):
                self.lab.fetch(other, 1)
        with self.assertRaisesRegex(ValueError, "no submission 1 you can see"):        # nor handed over
            self.lab.handover(self.agent(dev), {"id": 1, "estimate": 50, "low": 49, "high": 51, "note": "not mine"})
        self.assertEqual([p["id"] for p in self.lab.board(f1)["programs"]], [1])
        self.assertNotIn("Counting up", self.lab.board(f1)["page"])
        server, url = serve(self.lab)                                                  # and what lab.py prints
        try:
            folder = os.path.join(self.dir.name, "agent")
            os.makedirs(folder)
            shutil.copy(TOOL, folder)
            with open(os.path.join(folder, ".lab"), "w") as f:
                json.dump({"url": url, "token": self.lab.admit(dev, self.task.limits, {}), "cases": "cases",
                           "commands": ["submit", "board", "fetch", "handover", "status"]}, f)
            shown = subprocess.run([sys.executable, "lab.py", "board"], cwd=folder, capture_output=True, text=True).stdout
        finally:
            server.shutdown()
            server.server_close()
        self.assertTrue(shown.startswith(out["page"] + "\n\nYour line's programs, oldest first:\nprogram 2  practice score 0.0"), shown)
        self.assertIn("\nHand-over notes, newest first:\n- a0 handed over program 11", shown)

    def test_the_open_board_is_unchanged(self):
        self.open(ORGANIZATIONS["open_board"]())
        a = self.agent(AgentSpec(0))
        for k in range(10):
            self.lab.submit(a, program(k), f"try {k}")
        out = self.lab.board(a)
        self.assertNotIn("page", out)
        self.assertNotIn("title", out)
        self.assertEqual([p["id"] for p in out["programs"]], list(range(10, 2, -1)))  # the best eight, best first


class AssignedTest(unittest.TestCase):
    """The runner's use of `assign`, on the stub task (no Docker)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask()
        self.agent = agents.ScriptedAgent(self.task.fake_agent)

    def tearDown(self):
        self.dir.cleanup()

    def colony(self, folder, org=None):
        return run_colony(self.task, org or Lines(), "w0", self.task.build_world(1), self.agent, folder,
                          os.path.join(self.dir.name, "work"), log=lambda line: None)

    def test_a_bad_assignment_is_refused(self):
        class Bad(Lines):
            def assign(self, specs, history):
                return specs[::-1]
        record = Record(os.path.join(self.dir.name, "record.jsonl"))
        try:
            with self.assertRaisesRegex(ValueError, "same indexes and units"):
                _assigned(Bad(), [AgentSpec(0), AgentSpec(1)], 0, record)
            specs = [AgentSpec(0), AgentSpec(1)]
            self.assertEqual(_assigned(ORGANIZATIONS["open_board"](), specs, 0, record), specs)
            self.assertEqual(record.of("assignment"), [])                            # nothing changed, nothing recorded
            got = _assigned(Lines(), specs, 0, record)
            self.assertEqual([s.role for s in got], ["founder", "founder"])
            self.assertEqual(record.of("assignment")[0]["specs"], [asdict(s) for s in got])
            record.append({"kind": "assignment", "round": 1, "specs": [asdict(AgentSpec(2, group=7, role="x"))]})
            self.assertEqual(_assigned(Lines(), [AgentSpec(2)], 1, record), [AgentSpec(2, group=7, role="x")])
        finally:
            record.close()

    def test_an_interrupted_colony_runs_the_recorded_assignment(self):
        whole = os.path.join(self.dir.name, "whole")
        self.colony(whole)
        events = read(os.path.join(whole, "record.jsonl"))
        self.assertEqual([e["round"] for e in events if e["kind"] == "assignment"], [0, 1, 2])
        cut = next(i for i, e in enumerate(events) if e["kind"] == "assignment" and e["round"] == 1)
        changed = dict(events[cut], specs=[dict(s, role="changed", brief=f"CHANGED {s['index']}") for s in events[cut]["specs"]])
        folder = os.path.join(self.dir.name, "cut")
        shutil.copytree(os.path.join(whole, "subs"), os.path.join(folder, "subs"))
        with open(os.path.join(folder, "record.jsonl"), "w") as f:
            f.writelines(json.dumps(e) + "\n" for e in events[:cut] + [changed])
        self.colony(folder)
        after = read(os.path.join(folder, "record.jsonl"))
        self.assertEqual([e["round"] for e in after if e["kind"] == "assignment"], [0, 1, 2])
        self.assertEqual({e["role"] for e in after if e["kind"] == "session_start" and e["round"] == 1}, {"changed"})
        for s in changed["specs"]:
            with open(os.path.join(folder, "sessions", f"a{s['index']}.json")) as f:
                self.assertIn(f"CHANGED {s['index']}", json.load(f)["brief"])
        self.assertEqual(Counter(e["kind"] for e in after)["session_end"], 12)

    def test_other_organizations_record_no_assignment(self):
        folder = os.path.join(self.dir.name, "open")
        self.colony(folder, ORGANIZATIONS["open_board"]())
        events = read(os.path.join(folder, "record.jsonl"))
        self.assertFalse([e for e in events if e["kind"] == "assignment"])
        self.assertEqual({e["role"] for e in events if e["kind"] == "session_start"}, {""})


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class SequencesColonyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.task = Sequences()
        self.world = self.task.build_world(109)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def colony(self, org, name):
        folder = os.path.join(self.tmp, name)
        run_colony(self.task, ORGANIZATIONS[org](), "seed109", self.world, agents.ScriptedAgent(self.task.fake_agent),
                   folder, os.path.join(self.tmp, "work", name), log=lambda line: None)
        return folder

    def test_a_lines_colony(self):
        folder = self.colony("lines", "lines")
        path = os.path.join(folder, "record.jsonl")
        events = read(path)
        kinds = Counter(e["kind"] for e in events)
        self.assertEqual((kinds["session_start"], kinds["session_end"], kinds["handover"], kinds["colony_end"]), (12, 12, 12, 1))
        self.assertEqual([e["round"] for e in events if e["kind"] == "assignment"], [0, 1, 2])
        starts = [e for e in events if e["kind"] == "session_start"]
        self.assertTrue(all(isinstance(e["group"], int) and e["role"] for e in starts))
        self.assertEqual([e["role"] for e in starts if e["round"] == 0], ["founder"] * 4)
        self.assertEqual(sorted(e["group"] for e in starts if e["round"] == 0), [0, 1, 2, 3])
        for r in (1, 2):
            roles = Counter(e["role"] for e in starts if e["round"] == r)
            self.assertIn(roles["scout"], (1, 2), r)
            self.assertEqual(sum(roles.values()), 4)
            self.assertLessEqual(set(roles), {"scout", "developer", "tester"})
            self.assertEqual(len({e["group"] for e in starts if e["round"] == r}), 4, r)   # one agent per line per round
        for s in (e for e in events if e["kind"] == "submission"):
            self.assertEqual(s["group"], next(e["group"] for e in starts if e["agent"] == s["agent"]))
        with open(path) as f:
            before = f.read()
        self.colony("lines", "lines")                                                  # resuming a finished colony
        with open(path) as f:
            self.assertEqual(f.read(), before)

    def test_an_open_board_plus_colony(self):
        events = read(os.path.join(self.colony("open_board_plus", "plus"), "record.jsonl"))
        kinds = Counter(e["kind"] for e in events)
        self.assertEqual((kinds["session_start"], kinds["session_end"], kinds["handover"], kinds["colony_end"]), (12, 12, 12, 1))
        self.assertEqual(kinds["assignment"], 0)
        self.assertGreater(kinds["fetch"], 0)
