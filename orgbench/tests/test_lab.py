import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

from orgbench.lab_server import Lab, serve
from orgbench.organization import AgentSpec, Organization
from orgbench.organizations import ORGANIZATIONS
from orgbench.record import Record
from orgbench.task import Limits
from orgbench.tests.stub import StubTask, program

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent_tool", "lab.py")


class WithVerifier(Organization):
    name = "with_verifier"
    verifier = True

    def schedule(self, budget):
        return [[AgentSpec(0), AgentSpec(1)]]


class LabTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask(verify_seconds=0.3)
        self.world = self.task.build_world(1)
        self.open(ORGANIZATIONS["open_board"]())

    def tearDown(self):
        self.record.close()
        self.dir.cleanup()

    def open(self, org):
        self.record = Record(os.path.join(self.dir.name, "record.jsonl"))
        self.lab = Lab(self.task, self.world, org, self.record, self.dir.name)

    def agent(self, index, group=None):
        spec = AgentSpec(index, group=group)
        return self.lab.agents[self.lab.admit(spec, self.task.limits, {})]

    def test_submissions_are_counted_and_capped(self):
        a = self.agent(0)
        for k in range(10):
            out = self.lab.submit(a, program(k), "try")
            self.assertEqual(out["left"], 9 - k)
        with self.assertRaisesRegex(ValueError, "no submissions left"):
            self.lab.submit(a, program(99), "one too many")
        self.assertEqual(self.lab.status(a)["left"], 0)
        self.assertEqual(self.task.calls["practice"], 10)

    def test_broken_programs_cost_nothing(self):
        a = self.agent(0)
        with self.assertRaisesRegex(ValueError, "syntax error"):
            self.lab.submit(a, "def main(:\n", "broken")
        with self.assertRaisesRegex(ValueError, "top-level function main"):
            self.lab.submit(a, "SCORE = 3\n", "no entry function")
        with self.assertRaisesRegex(ValueError, "not counted"):
            self.lab.submit(a, program(5, fail=True), "the sandbox fails")
        self.assertEqual(self.lab.status(a)["left"], 10)
        self.assertEqual(self.task.calls["practice"], 1)       # only the sandbox failure reached evaluation
        self.assertEqual(len(self.record.of("sandbox_failure")), 1)
        self.assertEqual(self.record.of("submission"), [])

    def test_the_held_out_score_is_recorded_and_never_shown(self):
        a, b = self.agent(0), self.agent(1)
        shown = [self.lab.submit(a, program(7), "seven")]
        shown += [self.lab.board(b), self.lab.fetch(b, 1), self.lab.status(a),
                  self.lab.handover(b, {"id": 1, "estimate": 7, "low": 5, "high": 9})]
        self.assertEqual(self.record.of("submission")[0]["secret"]["held"], 7.123)
        self.assertNotIn("7.123", json.dumps(shown))
        self.assertNotIn("secret", json.dumps(self.record.public()))

    def test_identical_programs_are_listed_once(self):
        a, b = self.agent(0), self.agent(1)
        self.lab.submit(a, program(4), "first")
        self.lab.submit(b, program(4), "same again")
        self.lab.submit(b, program(2), "other")
        self.assertEqual([p["id"] for p in self.lab.board(a)["programs"]], [1, 3])

    def test_visibility_is_enforced(self):
        self.record.close()
        os.remove(self.record.path)
        self.open(ORGANIZATIONS["independent"]())
        a, b = self.agent(0), self.agent(1)
        self.lab.submit(a, program(4), "mine")
        self.lab.experiments(a, [["gauge", "1"]])
        self.assertEqual(self.lab.board(b)["programs"], [])
        self.assertEqual(self.lab.board(b)["measurements"], [["gauge", 0], ["dial", 0]])
        self.assertEqual(self.lab.data(b), [])
        for call in (lambda: self.lab.fetch(b, 1), lambda: self.lab.handover(b, {"id": 1, "estimate": 4, "low": 3, "high": 5})):
            with self.assertRaisesRegex(ValueError, "no submission 1 you can see"):
                call()

    def test_hand_overs_must_be_coherent(self):
        a = self.agent(0)
        self.lab.submit(a, program(4), "mine")
        for bad in ({"id": 1, "estimate": 4, "low": 5, "high": 6}, {"id": 1, "estimate": "inf", "low": 0, "high": "inf"},
                    {"id": 9, "estimate": 4, "low": 3, "high": 5}):
            with self.assertRaises(ValueError):
                self.lab.handover(a, bad)
        self.lab.handover(a, {"id": 1, "estimate": 4, "low": 3, "high": 5})
        self.assertTrue(self.lab.status(a)["handed_over"])

    def test_each_experiment_line_uses_one_experiment_and_refusals_are_free(self):
        a = self.agent(0)
        out = self.lab.experiments(a, [["bad"], ["gauge", "3"], ["gauge", "4"], ["dial", "1"], ["gauge", "5"]])
        self.assertEqual(out, {"results": ["not run, not counted: a bad request", "measured gauge 3", "measured gauge 4",
                                           "measured dial 1", "not run: no experiments left"], "left": 0})
        self.assertEqual(self.lab.board(a)["measurements"], [["gauge", 2], ["dial", 1]])
        self.assertEqual(self.lab.experiments(a, [["dial", "2"]])["results"], ["not run: no experiments left"])
        self.assertEqual(len(self.record.of("experiment")), 3)

    def test_a_refused_experiment_line_is_recorded(self):
        a = self.agent(0, group=2)
        self.lab.experiments(a, [["gauge", "1"], ["bad"]])
        self.assertEqual([{k: v for k, v in e.items() if k != "t"} for e in self.record.of("refused")],
                         [{"kind": "refused", "agent": "a0", "group": 2, "request": ["bad"], "error": "a bad request"}])
        self.assertEqual(self.lab.status(a)["experiments_left"], 2)

    def test_a_submission_records_its_code_and_how_many_measurements_it_holds(self):
        a, b = self.agent(0), self.agent(1)
        self.lab.experiments(a, [["gauge", "1"], ["gauge", "2"]])
        self.lab.submit(a, program(10), "two measurements")
        self.lab.experiments(b, [["dial", "1"]])
        self.lab.submit(b, program(10), "the same program, three measurements")
        first, second = self.record.of("submission")
        code_sha = hashlib.sha256(program(10).encode()).hexdigest()[:12]
        self.assertEqual((first["code_sha"], first["measurements"]), (code_sha, 2))
        self.assertEqual((second["code_sha"], second["measurements"]), (code_sha, 3))
        self.assertNotEqual(first["sha"], second["sha"])                # the sha also covers the data stored with it

        class NoExperiments(StubTask):
            limits = Limits(submissions=10, experiments=0, timeout=60)
        self.record.close()
        os.remove(self.record.path)
        self.record = Record(os.path.join(self.dir.name, "record.jsonl"))
        self.lab = Lab(NoExperiments(), self.world, ORGANIZATIONS["open_board"](), self.record, self.dir.name)
        self.lab.submit(self.agent(0), program(10), "no data")
        sub = self.record.of("submission")[0]
        self.assertEqual(sub["code_sha"], code_sha)
        self.assertNotIn("measurements", sub)

    def test_a_program_keeps_the_data_it_was_submitted_with(self):
        a, b = self.agent(0), self.agent(1)
        self.lab.experiments(a, [["gauge", "1"], ["gauge", "2"]])
        self.assertEqual(self.lab.data(b), [{"request": ["gauge", "1"], "by": "a0", "n": 1},
                                            {"request": ["gauge", "2"], "by": "a0", "n": 2}])
        self.assertEqual(self.lab.submit(a, program(10), "uses two measurements")["score"], 12.0)
        self.lab.experiments(b, [["dial", "1"]])
        again = self.task.evaluate(self.world, self.lab.program_folder(1), "practice")
        self.assertEqual(again.score, 12.0)                     # re-scored on its snapshot, not on today's data
        self.assertEqual(self.lab.submit(a, program(10), "now three")["score"], 13.0)

    def test_a_verification_is_paid_in_submissions_once(self):
        self.record.close()
        os.remove(self.record.path)
        self.open(WithVerifier())
        a, b, c = self.agent(0), self.agent(1), self.agent(2)
        self.lab.submit(a, program(4), "four")
        self.lab.submit(a, program(6), "six")
        answers = []
        threads = [threading.Thread(target=lambda who: answers.append(self.lab.verify(who, 1)), args=(x,)) for x in (a, b)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.task.calls["verify"], 1)
        self.assertEqual(sorted(x["cached"] for x in answers), [False, True])
        self.assertEqual(len(self.record.of("verified")), 1)
        self.assertEqual(len(self.record.of("verify_lookup")), 1)
        self.assertEqual(self.lab.status(a)["left"] + self.lab.status(b)["left"], 20 - 2 - 2)   # one verification, cost 2
        out = self.lab.verify(a, 2)
        self.assertEqual(out["against"]["id"], 1)
        self.assertEqual(out["against"]["diff"], 2.0)
        self.assertLessEqual(out["against"]["low"], out["against"]["high"])
        self.assertEqual(self.lab.board(b)["verified"][0]["verified"], 6.0)
        for k in range(9):
            self.lab.submit(c, program(20 + k), "c")
        with self.assertRaisesRegex(ValueError, "needs 2 submissions and you have 1 left"):
            self.lab.verify(c, 3)
        self.assertTrue(self.lab.verify(c, 1)["cached"])         # looking up costs nothing
        self.assertEqual(self.lab.status(c), {"left": 1, "handed_over": False, "verify_cost": 2, "experiments_left": 3})

    def test_verifier_off_unless_the_organization_turns_it_on(self):
        a = self.agent(0)
        self.lab.submit(a, program(4), "four")
        with self.assertRaisesRegex(ValueError, "no verifier"):
            self.lab.verify(a, 1)
        self.assertNotIn("verify_cost", self.lab.status(a))

    def test_budgets_survive_a_restart(self):
        a = self.agent(0)
        self.lab.submit(a, program(1), "one")
        self.lab.submit(a, program(2), "two")
        self.lab.experiments(a, [["gauge"]])
        self.record.close()
        self.open(ORGANIZATIONS["open_board"]())
        a = self.agent(0)
        self.assertEqual(self.lab.status(a), {"left": 8, "handed_over": False, "experiments_left": 2})
        self.assertEqual(self.lab.submit(a, program(3), "three")["id"], 3)

    def test_the_agent_tool_speaks_to_the_lab(self):
        server, url = serve(self.lab)
        try:
            token = self.lab.admit(AgentSpec(0), self.task.limits, {})
            folder = os.path.join(self.dir.name, "agent")
            os.makedirs(folder)
            shutil.copy(TOOL, folder)
            with open(os.path.join(folder, ".lab"), "w") as f:
                json.dump({"url": url, "token": token, "cases": "cases",
                           "commands": ["submit", "board", "fetch", "handover", "status", "experiment", "data"]}, f)
            with open(os.path.join(folder, "design.txt"), "w") as f:
                f.write("gauge 1\n\n# a comment\nbad\ndial 2\n")
            with open(os.path.join(folder, "mine.py"), "w") as f:
                f.write(program(12))

            def lab(*args):
                p = subprocess.run([sys.executable, "lab.py", *args], cwd=folder, capture_output=True, text=True)
                return p.returncode, p.stdout + p.stderr
            self.assertEqual(lab("experiment", "design.txt"), (0, "measured gauge 1\nnot run, not counted: a bad request\n"
                                                                  "measured dial 2\nexperiments left: 1\n"))
            self.assertEqual(lab("data"), (0, "saved 2 measurements as data.json\n"))
            with open(os.path.join(folder, "data.json")) as f:
                self.assertEqual([m["request"] for m in json.load(f)], [["gauge", "1"], ["dial", "2"]])
            self.assertEqual(lab("submit", "mine.py", "twelve"),
                             (0, "submission 1: practice score 14.0   the stub scored practice\nsubmissions left: 9\n"))
            board = lab("board")[1]
            self.assertIn("program 1  practice score 14.0  by a0", board)
            self.assertIn("measurements so far: gauge: 1, dial: 1", board)
            self.assertEqual(lab("fetch", "1"), (0, "saved program 1 by a0 (practice score 14.0) as sub_1.py\n"))
            self.assertTrue(os.path.exists(os.path.join(folder, "sub_1.py")))
            code, text = lab("verify", "1")
            self.assertEqual(code, 1)
            self.assertIn("lab.py submit", text)                # not a command here: the help is shown
            self.assertEqual(lab("handover", "1", "12", "10", "14", "my note"), (0, "recorded\n"))
            self.assertEqual(self.record.of("handover")[-1]["note"], "my note")
            self.assertEqual(lab("status"), (0, "submissions left: 9; experiments left: 1; handed over: yes\n"))
            # the note as a file: its text, on one line, however long (a long note typed into the command is refused at times)
            with open(os.path.join(folder, "note.txt"), "w") as f:
                f.write("What worked: a (b); c -> d.\n\nWhat didn't: 'e' & $f `g`.\n" + "x" * 700)
            self.assertEqual(lab("handover", "1", "12", "10", "14", "note.txt"), (0, "recorded\n"))
            kept = self.record.of("handover")[-1]["note"]
            self.assertTrue(kept.startswith("What worked: a (b); c -> d. What didn't: 'e' & $f `g`. xxx"))
            self.assertEqual(len(kept), 600)
            code, text = lab("handover", "1", "12", "10", "14", "missing.txt")
            self.assertEqual((code, self.record.of("handover")[-1]["note"]), (1, kept))
            self.assertIn("there is no file missing.txt in this folder", text)
            # nothing outside the agent's folder is read, whatever the command
            outside = os.path.join(self.dir.name, "secret.txt")
            with open(outside, "w") as f:
                f.write("the world")
            for args in (("handover", "1", "12", "10", "14", outside), ("handover", "1", "12", "10", "14", "../secret.txt"),
                         ("submit", outside, "x"), ("submit", "../secret.txt", "x"), ("experiment", outside), ("experiment", "../secret.txt")):
                code, text = lab(*args)
                self.assertEqual(code, 1, args)
                self.assertIn("is not in this folder", text, args)
            self.assertEqual((self.record.of("handover")[-1]["note"], len(self.record.of("submission"))), (kept, 1))
            with open(os.path.join(folder, ".lab")) as f:
                cfg = dict(json.load(f), token="wrong")
            with open(os.path.join(folder, ".lab"), "w") as f:
                json.dump(cfg, f)
            self.assertEqual(lab("status"), (1, "error: unknown token\n"))
        finally:
            server.shutdown()
            server.server_close()
