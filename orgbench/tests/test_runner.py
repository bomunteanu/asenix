import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from unittest import mock

from orgbench import agents
from orgbench.cli import main
from orgbench.organizations import ORGANIZATIONS
from orgbench.record import read
from orgbench.runner import run_colony
from orgbench.task import Limits
from orgbench.tests.stub import SECRET, StubTask

# The real command line, with the stub task added to the list of tasks.
CLI = ("import sys; from orgbench.tasks import TASKS; from orgbench.tests.stub import StubTask; "
       "TASKS['stub'] = StubTask; from orgbench.cli import main; sys.exit(main(sys.argv[1:]))")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask()
        self.agent = agents.ScriptedAgent(self.task.fake_agent)

    def tearDown(self):
        self.dir.cleanup()

    def colony(self, org, name="w0", linger=0.0):
        folder = os.path.join(self.dir.name, "run", org, name)
        end = run_colony(self.task, ORGANIZATIONS[org](), name, self.task.build_world(1, linger), self.agent, folder,
                         os.path.join(self.dir.name, "work", org), log=lambda line: None)
        return end, read(os.path.join(folder, "record.jsonl"))

    def test_all_four_organizations_run_to_the_end(self):
        for org in ORGANIZATIONS:
            end, events = self.colony(org)
            kinds = Counter(e["kind"] for e in events)
            sessions = 1 if org == "solo_long" else 12
            self.assertEqual((kinds["session_start"], kinds["session_end"], kinds["handover"]), (sessions,) * 3, org)
            self.assertEqual(kinds["colony_end"], 1, org)
            self.assertTrue(all(e["exit"] == 0 for e in events if e["kind"] == "session_end"), org)
            held = {e["id"]: e["secret"]["held"] for e in events if e["kind"] == "submission"}
            self.assertEqual(end["delivered"], held[end["selected"]], org)
            self.assertEqual(end["best_produced"], max(held.values()), org)
            self.assertEqual(kinds["hook"], 1 if org == "keiretsu" else 0, org)
        solo = read(os.path.join(self.dir.name, "run", "solo_long", "w0", "record.jsonl"))
        start = next(e for e in solo if e["kind"] == "session_start")
        self.assertEqual(start["limits"]["submissions"], 12 * self.task.limits.submissions)

    def test_agent_folders_hold_only_public_files(self):
        self.colony("open_board")
        allowed = {"lab.py", ".lab", "program.py", "linger", "mine.py"}
        for folder, _, files in os.walk(os.path.join(self.dir.name, "work")):
            for name in files:
                self.assertTrue(name in allowed or name.startswith("sub_"), os.path.join(folder, name))
                with open(os.path.join(folder, name)) as f:
                    self.assertNotIn(SECRET, f.read())

    def test_an_interrupted_colony_resumes_where_its_record_ends(self):
        self.colony("open_board")
        events = read(os.path.join(self.dir.name, "run", "open_board", "w0", "record.jsonl"))
        cut = next(i for i, e in enumerate(events) if e["kind"] == "session_end" and e["round"] == 1)
        folder = os.path.join(self.dir.name, "run", "cut", "w0")
        shutil.copytree(os.path.join(self.dir.name, "run", "open_board", "w0", "subs"), os.path.join(folder, "subs"))
        with open(os.path.join(folder, "record.jsonl"), "w") as f:
            f.writelines(json.dumps(e) + "\n" for e in events[:cut])
        unfinished = ({e["agent"] for e in events[:cut] if e["kind"] == "session_start"}
                      - {e["agent"] for e in events[:cut] if e["kind"] == "session_end"})
        run_colony(self.task, ORGANIZATIONS["open_board"](), "w0", self.task.build_world(1), self.agent, folder,
                   os.path.join(self.dir.name, "work", "cut"), log=lambda line: None)
        after = read(os.path.join(folder, "record.jsonl"))
        ends = Counter(e["agent"] for e in after if e["kind"] == "session_end")
        self.assertEqual(set(ends.values()), {1})
        self.assertEqual(len(ends), 12)
        self.assertEqual({e["agent"] for e in after if e["kind"] == "session_start" and e["resumed"]}, unfinished)
        self.assertTrue(unfinished)
        self.assertEqual(sorted(e["round"] for e in after if e["kind"] == "round_end"), [0, 1, 2])
        per_agent = Counter(e["agent"] for e in after if e["kind"] == "submission")
        self.assertLessEqual(max(per_agent.values()), self.task.limits.submissions)

    def test_a_session_is_retried_once_only_if_it_never_used_the_lab(self):
        class Quiet(agents.ScriptedAgent):
            retries = 1

            def command(self, brief, limits):
                return [sys.executable, "-c", "pass"]
        folder, limits = self.dir.name, Limits(timeout=30)
        with mock.patch("orgbench.children.pause") as pause:
            self.assertEqual(agents.run_session(Quiet("unused"), folder, "", limits, lambda: False)["attempts"], 2)
            self.assertEqual(agents.run_session(Quiet("unused"), folder, "", limits, lambda: True)["attempts"], 1)
            self.assertEqual(agents.run_session(self.agent, folder, "", limits, lambda: False)["attempts"], 1)
            self.assertEqual(pause.call_count, 1)

    def test_agent_folders_must_be_outside_the_repository(self):
        with self.assertRaises(SystemExit) as stop:
            main(["run", "--task", "workshop", "--agent", "scripted", "--worlds", "world0",
                  "--out", os.path.join(self.dir.name, "out"), "--work", os.path.join(ROOT, "agents")])
        self.assertIn("outside any repository", str(stop.exception))

    def test_a_killed_run_leaves_no_process_behind_and_resumes(self):
        worlds = os.path.join(self.dir.name, "worlds")
        os.makedirs(os.path.join(worlds, "stub"))
        with open(os.path.join(worlds, "stub", "w0.json"), "w") as f:
            json.dump(self.task.build_world(1, linger=2.0), f)
        out = os.path.join(self.dir.name, "out")
        cmd = [sys.executable, "-c", CLI, "run", "--task", "stub", "--orgs", "open_board", "--agent", "scripted",
               "--out", out, "--work", os.path.join(self.dir.name, "work"), "--worlds-dir", worlds]
        record = os.path.join(out, "stub", "open_board", "w0", "record.jsonl")
        first = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 60
        while time.time() < deadline:                   # wait until round 1 is under way
            if os.path.exists(record) and sum(e["kind"] == "session_start" for e in read(record)) == 8:
                break
            time.sleep(0.2)
        time.sleep(0.5)
        first.send_signal(signal.SIGTERM)
        self.assertEqual(first.wait(30), 143)
        time.sleep(1)
        ps = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout
        self.assertNotIn(self.task.fake_agent, ps)
        events = read(record)
        self.assertEqual(sum(e["kind"] == "session_end" for e in events), 4)
        second = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("Delivered score", second.stdout)
        events = read(record)
        self.assertEqual(Counter(e["agent"] for e in events if e["kind"] == "session_end"),
                         Counter(f"a{i}" for i in range(12)))
        self.assertEqual(sum(e["kind"] == "session_start" and e["resumed"] for e in events), 4)
