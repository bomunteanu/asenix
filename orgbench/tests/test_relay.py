import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from dataclasses import asdict
from unittest import mock

from orgbench import agents, brief, lab_server
from orgbench.lab_server import Lab, serve
from orgbench.organization import AgentSpec, Budget
from orgbench.organizations import ORGANIZATIONS, REFERENCES
from orgbench.organizations.open_board import OpenBoard
from orgbench.organizations.relay import SECOND, Relay
from orgbench.record import Record, read
from orgbench.runner import run_colony
from orgbench.tests.stub import StubTask, program

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent_tool", "lab.py")
WAIT_LINE = ("  python3 lab.py wait                   holds until a program better than the best one there was when you "
             "started appears on the board, or 90 seconds have passed, and says which.")
USAGE_LINE = ("  python3 lab.py wait                     hold until a better program than the best one there was when you "
              "started appears on the board")
COMMANDS = ["submit", "board", "fetch", "handover", "status", "experiment", "data"]      # the stub task's, without `wait`
EXISTING = ("open_board", "independent", "solo_long", "keiretsu", "lines", "open_board_plus", "open_board_pairs")


def specs(first, n):
    return [AgentSpec(i, units=1 + (i % 2)) for i in range(first, first + n)]


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.org = Relay()

    def test_registered_and_the_open_board_otherwise(self):
        self.assertIs(ORGANIZATIONS["relay"], Relay)
        self.assertEqual(REFERENCES, ("solo_long", "independent", "open_board"))
        board = OpenBoard()
        self.assertEqual(self.org.text, board.text)
        self.assertEqual([[asdict(s) for s in r] for r in self.org.schedule(Budget())],
                         [[asdict(s) for s in r] for r in board.schedule(Budget())])
        self.assertEqual((self.org.board_title, self.org.board_rows, self.org.note_rows, self.org.verifier), ("", 8, 8, False))
        entry = {"kind": "submission", "id": 1, "agent": "a0", "group": None, "practice": 1.0, "sha": "x"}
        for role in ("first", "second"):
            self.assertTrue(self.org.can_see(AgentSpec(5, role=role), entry, [entry]))
            self.assertTrue(self.org.lists(AgentSpec(5, role=role), entry, [entry]))

    def test_rounds_of_four_two_and_one(self):
        history = [{"kind": "session_start", "agent": "a0", "round": 0, "group": None, "role": "first"},
                   {"kind": "submission", "id": 1, "agent": "a0", "group": None, "practice": 3.0, "sha": "x", "note": ""}]
        for n, roles in ((4, ["first", "first", "second", "second"]), (2, ["first", "second"]), (1, ["first"])):
            for past in ([], history):
                given = specs(4, n)
                got = self.org.assign(list(given), past)
                self.assertEqual([(s.index, s.units, s.group) for s in got], [(s.index, s.units, s.group) for s in given])
                self.assertEqual([s.role for s in got], roles)
                self.assertEqual([s.brief for s in got], [SECOND if r == "second" else "" for r in roles])
                self.assertEqual(got, self.org.assign(list(given), past))              # the same when called twice
                self.assertEqual(given, specs(4, n))                                    # the specs given are not changed

    def test_only_the_second_pair_waits(self):
        self.assertTrue(self.org.waits(AgentSpec(2, role="second")))
        for role in ("first", "", "founder"):
            self.assertFalse(self.org.waits(AgentSpec(0, role=role)), role)
        self.assertEqual([self.org.waits(s) for s in self.org.assign(specs(0, 4), [])], [False, False, True, True])

    def test_the_second_paragraph_is_saved_exactly(self):
        self.assertTrue(SECOND.startswith("YOUR JOB: two other researchers who started at the same moment as you"))
        self.assertTrue(SECOND.endswith("If three waits in a row report nothing, start from the best program on the board yourself."))
        self.assertIn("First run `python3 lab.py wait`: it returns when a program better than the best one there was when "
                      "you started appears on the board, or after 90 seconds (then run it again).", SECOND)
        self.assertNotIn("\n", SECOND)


class WaitTest(unittest.TestCase):
    """`Lab.wait` on the stub task, with a short WAIT_SECONDS."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask()
        self.world = self.task.build_world(1)
        self.record = Record(os.path.join(self.dir.name, "record.jsonl"))
        self.lab = Lab(self.task, self.world, Relay(), self.record, self.dir.name)
        patch = mock.patch.object(lab_server, "WAIT_SECONDS", 1.5)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self.record.close()
        self.dir.cleanup()

    def agent(self, index, role, lab=None):
        lab = lab or self.lab
        return lab.agents[lab.admit(AgentSpec(index, role=role), self.task.limits, {})]

    def start(self, agent):
        """The agent's session starts now, later (in the record's hundredths of a second) than anything before it."""
        time.sleep(0.03)
        self.record.append({"kind": "session_start", "agent": agent.spec.name, "round": 0, "group": None,
                            "role": agent.spec.role})

    def wait(self, agent):
        """lab.wait, checking that it wrote exactly one `wait` event that agrees with what it returned."""
        before = len(self.record.of("wait"))
        out = self.lab.wait(agent)
        events = self.record.of("wait")
        self.assertEqual(len(events), before + 1)
        self.assertEqual({k: v for k, v in events[-1].items() if k != "t"},
                         {"kind": "wait", "agent": agent.spec.name, "seconds": out["seconds"], "id": out.get("id")})
        self.assertEqual(out["seconds"], round(out["seconds"], 1))
        return out

    def test_refused_without_the_command(self):
        for role in ("first", ""):
            with self.assertRaisesRegex(ValueError, "^this command is not available to you$"):
                self.lab.wait(self.agent(0, role))
        board = Lab(self.task, self.world, OpenBoard(), self.record, self.dir.name)
        with self.assertRaisesRegex(ValueError, "^this command is not available to you$"):
            board.wait(self.agent(2, "second", board))                                # the organization decides, not the role
        self.assertEqual(self.record.of("wait"), [])

    def test_returns_at_once_when_a_better_program_came_after_the_start(self):
        a0, a2 = self.agent(0, "first"), self.agent(2, "second")
        self.lab.submit(a0, program(10), "before")
        self.start(a2)
        self.lab.submit(a0, program(20), "after")
        t0 = time.time()
        out = self.wait(a2)
        self.assertLess(time.time() - t0, 0.5)
        self.assertLess(out["seconds"], 0.5)
        self.assertEqual({k: v for k, v in out.items() if k != "seconds"}, {"better": True, "id": 2, "score": 20.0, "by": "a0"})

    def test_a_program_no_better_than_the_best_from_before_does_not_count(self):
        a0, a1, a2 = self.agent(0, "first"), self.agent(1, "first"), self.agent(2, "second")
        self.lab.submit(a0, program(30), "the best before")
        self.lab.submit(a1, program(10), "worse, before")
        self.start(a2)
        self.lab.submit(a1, program(30, extra="# again"), "only as good")
        self.lab.submit(a1, program(25), "worse")
        out = self.wait(a2)
        self.assertEqual(out["better"], False)
        self.assertGreaterEqual(out["seconds"], 1.5)
        self.lab.submit(a0, program(31), "better")
        self.assertEqual({k: v for k, v in self.wait(a2).items() if k != "seconds"},
                         {"better": True, "id": 5, "score": 31.0, "by": "a0"})

    def test_programs_from_before_the_start_do_not_count(self):
        a0, a2 = self.agent(0, "first"), self.agent(2, "second")
        self.lab.submit(a0, program(10), "before")
        self.lab.submit(a0, program(50), "the best, before")
        self.start(a2)
        self.assertEqual(self.wait(a2)["better"], False)

    def test_the_most_recent_session_start_counts(self):
        a0, a2 = self.agent(0, "first"), self.agent(2, "second")
        self.start(a2)
        self.lab.submit(a0, program(10), "after the first start")
        self.start(a2)                                                                 # a resumed session starts again
        self.assertEqual(self.wait(a2)["better"], False)

    def test_holds_until_another_agent_submits_a_better_program(self):
        a0, a1, a2 = self.agent(0, "first"), self.agent(1, "first"), self.agent(2, "second")
        self.lab.submit(a0, program(40), "before")
        self.start(a2)
        worse = threading.Timer(0.5, lambda: self.lab.submit(a1, program(20), "worse"))
        better = threading.Timer(1.0, lambda: self.lab.submit(a0, program(45), "better"))
        with mock.patch.object(lab_server, "WAIT_SECONDS", 10):
            worse.start()
            better.start()
            t0 = time.time()
            out = self.wait(a2)
            took = time.time() - t0
        worse.join()
        better.join()
        self.assertEqual({k: v for k, v in out.items() if k != "seconds"}, {"better": True, "id": 3, "score": 45.0, "by": "a0"})
        self.assertGreaterEqual(took, 0.9)
        self.assertLess(took, 3.0)
        self.assertGreaterEqual(out["seconds"], 0.9)

    def test_gives_up_after_wait_seconds(self):
        a2 = self.agent(2, "second")
        self.start(a2)
        t0 = time.time()
        out = self.wait(a2)
        took = time.time() - t0
        self.assertEqual(set(out), {"better", "seconds"})
        self.assertEqual(out["better"], False)
        self.assertGreaterEqual(out["seconds"], 1.5)
        self.assertLess(out["seconds"], 2.2)
        self.assertGreaterEqual(took, 1.5)
        self.assertLess(took, 2.2)

    def test_one_event_each_time(self):
        a0, a2 = self.agent(0, "first"), self.agent(2, "second")
        self.start(a2)
        self.wait(a2)
        self.lab.submit(a0, program(5), "after")
        self.wait(a2)
        self.wait(a2)
        self.assertEqual([e["id"] for e in self.record.of("wait")], [None, 1, 1])
        self.assertEqual([e["agent"] for e in self.record.of("wait")], ["a2"] * 3)

    def test_with_nothing_before_a_program_must_beat_the_starting_point(self):
        a0, a2 = self.agent(0, "first"), self.agent(2, "second")
        self.start(a2)
        self.lab.submit(a0, program(-5), "a poor program")
        self.lab.submit(a0, program(0), "the starting program, submitted to see its score")
        self.assertEqual(self.wait(a2)["better"], False)
        self.lab.submit(a0, program(0.1), "the first program better than the starting point")
        self.assertEqual({k: v for k, v in self.wait(a2).items() if k != "seconds"},
                         {"better": True, "id": 3, "score": 0.1, "by": "a0"})

    def test_programs_below_the_starting_point_before_the_start_do_not_lower_the_bar(self):
        a0, a2 = self.agent(0, "first"), self.agent(2, "second")
        self.lab.submit(a0, program(-5), "a poor program from an earlier round")
        self.start(a2)
        self.lab.submit(a0, program(-1), "better than that, worse than the starting point")
        self.assertEqual(self.wait(a2)["better"], False)

    def test_of_several_the_best(self):
        a0, a1, a2 = self.agent(0, "first"), self.agent(1, "first"), self.agent(2, "second")
        self.lab.submit(a0, program(10), "before")
        self.start(a2)
        for agent, score in ((a0, 20), (a1, 40), (a0, 30)):
            self.lab.submit(agent, program(score), "after")
        self.assertEqual({k: v for k, v in self.wait(a2).items() if k != "seconds"},
                         {"better": True, "id": 3, "score": 40.0, "by": "a1"})

    def test_without_a_session_start_the_first_call_is_the_start(self):
        a0, a2 = self.agent(0, "first"), self.agent(2, "second")
        self.lab.submit(a0, program(10), "before the first call")
        time.sleep(0.03)
        self.assertEqual(self.wait(a2)["better"], False)
        self.lab.submit(a0, program(20), "between the calls")
        self.assertEqual(self.wait(a2)["id"], 2)                                        # still measured from the first call

    def test_only_programs_it_can_see(self):
        class Hidden(Relay):
            def can_see(self, viewer, entry, history):
                return entry["agent"] != "a1"
        self.lab = Lab(self.task, self.world, Hidden(), self.record, self.dir.name)
        a0, a1, a2 = self.agent(0, "first"), self.agent(1, "first"), self.agent(2, "second")
        self.lab.submit(a0, program(10), "seen, before")
        self.lab.submit(a1, program(90), "hidden, before")
        self.start(a2)
        self.lab.submit(a1, program(95), "hidden, after")
        self.lab.submit(a0, program(11), "seen, after")
        self.assertEqual(self.wait(a2)["id"], 4)


class ToolTest(unittest.TestCase):
    """What `python3 lab.py wait` prints, against a served lab."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask()
        self.record = Record(os.path.join(self.dir.name, "record.jsonl"))
        self.lab = Lab(self.task, self.task.build_world(1), Relay(), self.record, self.dir.name)
        self.server, self.url = serve(self.lab)
        patch = mock.patch.object(lab_server, "WAIT_SECONDS", 1)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.record.close()
        self.dir.cleanup()

    def folder(self, name, spec, commands):
        folder = os.path.join(self.dir.name, name)
        os.makedirs(folder)
        shutil.copy(TOOL, folder)
        with open(os.path.join(folder, ".lab"), "w") as f:
            json.dump({"url": self.url, "token": self.lab.admit(spec, self.task.limits, {}), "cases": "cases",
                       "commands": commands}, f)
        return folder

    def run_tool(self, folder, *args):
        p = subprocess.run([sys.executable, "lab.py", *args], cwd=folder, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_both_answers(self):
        second = AgentSpec(2, role="second")
        folder = self.folder("a2", second, COMMANDS + ["wait"])
        self.record.append({"kind": "session_start", "agent": "a2", "round": 0, "group": None, "role": "second"})
        code, text = self.run_tool(folder, "wait")
        seconds = self.record.of("wait")[-1]["seconds"]
        self.assertEqual((code, text), (0, f"nothing better has appeared in {seconds:.0f} seconds. Run python3 lab.py wait again.\n"))
        self.assertEqual(text, "nothing better has appeared in 1 seconds. Run python3 lab.py wait again.\n")
        a0 = self.lab.agents[self.lab.admit(AgentSpec(0, role="first"), self.task.limits, {})]
        self.lab.submit(a0, program(12), "after")
        self.assertEqual(self.run_tool(folder, "wait"),
                         (0, "a better program has appeared: program 1 by a0, practice score 12.0. "
                             "Fetch it with: python3 lab.py fetch 1\n"))
        code, text = self.run_tool(folder, "help")
        self.assertEqual(code, 1)
        self.assertIn(USAGE_LINE, text.splitlines())

    def test_refused_when_not_in_the_commands(self):
        folder = self.folder("a0", AgentSpec(0, role="first"), COMMANDS)
        code, text = self.run_tool(folder, "wait")
        self.assertEqual(code, 1)
        self.assertIn("lab.py submit", text)                                            # not a command here: the help is shown
        self.assertNotIn("wait", text)
        forged = self.folder("forged", AgentSpec(1, role="first"), COMMANDS + ["wait"])  # and the lab refuses it too
        self.assertEqual(self.run_tool(forged, "wait"), (1, "error: this command is not available to you\n"))
        self.assertEqual(self.record.of("wait"), [])


class BriefTest(unittest.TestCase):
    def setUp(self):
        self.task = StubTask()
        self.world = self.task.build_world(1)

    def compose(self, org, spec):
        return brief.compose(self.task, self.world, org, spec, self.task.limits.scaled(spec.units),
                             self.task.agent_context(self.world, spec.index, False), False)

    def test_the_second_pair_is_told_to_wait_and_the_first_pair_reads_the_open_board(self):
        relay = Relay()
        for r, round_ in enumerate(relay.schedule(Budget())):
            got = relay.assign(list(round_), [])
            first = [self.compose(relay, s) for s in got[:2]]
            second = [self.compose(relay, s) for s in got[2:]]
            for spec, text in zip(got[:2], first):
                self.assertEqual(text, self.compose(OpenBoard(), AgentSpec(spec.index)))
                self.assertNotIn("lab.py wait", text)
            for text, plain in zip(second, first):
                self.assertIn(WAIT_LINE + "\n  python3 lab.py handover ID ESTIMATE LOW HIGH NOTEFILE\n", text)
                self.assertIn(OpenBoard.text + "\n\n" + SECOND + "\n\n", text)
                self.assertEqual(text.replace(WAIT_LINE + "\n", "", 1).replace("\n\n" + SECOND, "", 1), plain)


class ColonyTest(unittest.TestCase):
    """Scripted colonies on the stub task (no Docker)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask()

    def tearDown(self):
        self.dir.cleanup()

    def colony(self, org):
        folder, work = os.path.join(self.dir.name, "run", org.name), os.path.join(self.dir.name, "work", org.name)
        run_colony(self.task, org, "w0", self.task.build_world(1), agents.ScriptedAgent(self.task.fake_agent), folder, work,
                   log=lambda line: None)
        return read(os.path.join(folder, "record.jsonl")), folder, work

    def given(self, folder, work, name):
        """The brief and the commands the session `name` was given."""
        with open(os.path.join(folder, "sessions", f"{name}.json")) as f:
            text = json.load(f)["brief"]
        with open(os.path.join(work, name, ".lab")) as f:
            return text, json.load(f)["commands"]

    def test_a_relay_colony_of_twelve(self):
        events, folder, work = self.colony(Relay())
        kinds = Counter(e["kind"] for e in events)
        self.assertEqual((kinds["session_start"], kinds["session_end"], kinds["handover"], kinds["colony_end"]), (12, 12, 12, 1))
        self.assertTrue(all(e["exit"] == 0 for e in events if e["kind"] == "session_end"))
        assignments = [e for e in events if e["kind"] == "assignment"]
        self.assertEqual([e["round"] for e in assignments], [0, 1, 2])
        for e in assignments:
            r = e["round"]
            self.assertEqual([s["index"] for s in e["specs"]], list(range(4 * r, 4 * r + 4)))
            self.assertEqual([s["role"] for s in e["specs"]], ["first", "first", "second", "second"])
            self.assertEqual([s["brief"] for s in e["specs"]], ["", "", SECOND, SECOND])
        starts = {e["agent"]: e for e in events if e["kind"] == "session_start"}
        for i in range(12):
            role = "second" if i % 4 >= 2 else "first"
            self.assertEqual((starts[f"a{i}"]["round"], starts[f"a{i}"]["role"]), (i // 4, role))
            text, commands = self.given(folder, work, f"a{i}")
            if role == "second":
                self.assertEqual(commands, COMMANDS + ["wait"])
                self.assertIn(WAIT_LINE, text)
                self.assertIn(SECOND, text)
            else:
                self.assertEqual(commands, COMMANDS)
                self.assertNotIn("lab.py wait", text)

    def test_existing_organizations_have_no_wait(self):
        for name in EXISTING:
            org = ORGANIZATIONS[name]()
            for spec in [s for r in org.schedule(Budget()) for s in r] + [AgentSpec(0, role="second")]:
                self.assertFalse(org.waits(spec), name)
            events, folder, work = self.colony(org)
            for e in (e for e in events if e["kind"] == "session_start"):
                text, commands = self.given(folder, work, e["agent"])
                self.assertNotIn("lab.py wait", text, name)
                self.assertNotIn("wait", commands, name)
                self.assertEqual(commands, COMMANDS, name)
            self.assertFalse([e for e in events if e["kind"] == "wait"], name)


if __name__ == "__main__":
    unittest.main()
