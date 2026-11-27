import os
import tempfile
import unittest

from orgbench import agents, scoring
from orgbench.organizations import ORGANIZATIONS
from orgbench.record import Record
from orgbench.report import report
from orgbench.runner import run_colony
from orgbench.tests.stub import StubTask


class ReadingRuleTest(unittest.TestCase):
    def test_paired_differences_use_shared_worlds(self):
        self.assertEqual(scoring.paired({"w0": 5.0, "w1": 7.0, "w2": 1.0}, {"w0": 4.0, "w1": 9.0}), (["w0", "w1"], [1.0, -2.0]))

    def test_a_difference_counts_when_its_interval_excludes_zero_over_six_worlds(self):
        self.assertTrue(scoring.counts([[3.0, 4.0, 5.0, 6.0, 4.0, 5.0]]))
        self.assertFalse(scoring.counts([[-3.0, 4.0, -5.0, 6.0, 1.0, -2.0]]))
        self.assertIsNone(scoring.interval([[3.0]]))

    def test_too_few_worlds_give_an_interval_and_no_verdict(self):
        iv, says = scoring.verdict([[3.0, 4.0, 5.0, 6.0, 4.0]])
        self.assertEqual(says, "too few worlds")
        self.assertLess(iv[0], iv[1])
        self.assertFalse(scoring.counts([[3.0, 4.0, 5.0, 6.0, 4.0]]))
        self.assertEqual(scoring.verdict([[3.0, 4.0, 5.0, 6.0, 4.0, 5.0], [1.0, 2.0]])[1], "too few worlds")
        low, high = scoring.interval([[1.0, 2.0, 3.0, 4.0], [10.0, 10.0]])     # two tasks: their means averaged
        self.assertLessEqual(low, (2.5 + 10) / 2)
        self.assertGreaterEqual(high, (2.5 + 10) / 2)


class ReportTest(unittest.TestCase):
    def test_the_report_shows_both_scores_and_the_comparison(self):
        task = StubTask()
        agent = agents.ScriptedAgent(task.fake_agent)
        with tempfile.TemporaryDirectory() as tmp:
            for org in ORGANIZATIONS:
                for seed in (1, 2):
                    run_colony(task, ORGANIZATIONS[org](), f"w{seed}", task.build_world(seed), agent,
                               os.path.join(tmp, "run", "stub", org, f"w{seed}"), os.path.join(tmp, "work", org, str(seed)),
                               log=lambda line: None)
            Record(os.path.join(tmp, "run", "stub", "open_board", "w3", "record.jsonl")).close()
            text = report(os.path.join(tmp, "run"))
        for needle in ("TASK stub: 2 world(s)", "Delivered score", "Best produced", "Paired differences in the delivered score against",
                       "Paired differences in the best produced score", "What each organization did", "Unfinished colonies"):
            self.assertIn(needle, text)
        for org in ORGANIZATIONS:
            self.assertIn(org, text)
        self.assertRegex(text, r"\[[-+][\d.]+, [-+][\d.]+\]: too few worlds")
