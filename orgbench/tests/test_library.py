import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from dataclasses import asdict
from unittest import mock

from orgbench import agents, brief, scoring
from orgbench.cli import main
from orgbench.lab_server import Lab, serve
from orgbench.organization import AgentSpec, Budget
from orgbench.organizations import ORGANIZATIONS
from orgbench.organizations.library import TEXT, Library
from orgbench.organizations.open_board import OpenBoard
from orgbench.record import Record, read
from orgbench.report import report
from orgbench.runner import _assigned, run_colony
from orgbench.sandbox import SandboxError
from orgbench.task import Limits
from orgbench.tasks.grokking import Grokking, measure, parts, space
from orgbench.tasks.grokking.task import DEFAULTS, EXAMPLES, FAKE
from orgbench.tests.stub import StubTask, program
from orgbench.tests.test_workshop import docker_ready

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = os.path.join(ROOT, "orgbench", "agent_tool", "lab.py")


def without(e, *keys):
    """An event without the keys that change from run to run."""
    return {k: v for k, v in e.items() if k not in ("t",) + keys}


def fields(line):
    """An experiment line as {name: value text}."""
    return dict(word.split("=") for word in line.split())


class DivisionTest(unittest.TestCase):
    """The grokking map divided into parts (parts.py)."""

    @classmethod
    def setUpClass(cls):
        cls.twelve = parts.division(12, 1, 8)

    def test_the_same_seed_gives_the_same_division_and_another_seed_another(self):
        self.assertEqual(parts.division(12, 1, 8), self.twelve)
        self.assertNotEqual([p["home"] for p in parts.division(12, 2, 8)], [p["home"] for p in self.twelve])
        self.assertEqual([list(p) for p in self.twelve], [["label", "home", "brief", "examples"]] * 12)
        self.assertEqual(json.loads(json.dumps(self.twelve)), self.twelve)                 # JSON-able as it is
        self.assertEqual(Grokking(train=measure.fake).division({}, 12, 1), self.twelve)

    def test_each_number_setting_of_the_homes_takes_n_evenly_spaced_levels(self):
        for n, seed in ((12, 1), (12, 2), (4, 1)):
            homes = [p["home"] for p in parts.division(n, seed, 8)]
            for name in parts.NUMBERS:
                levels = [parts.scale(name, h[name]) * n - 0.5 for h in homes]           # level k lies at (k + 0.5) / n
                self.assertEqual(sorted(round(x) for x in levels), list(range(n)), (n, seed, name))
                self.assertTrue(all(abs(x - round(x)) < 0.05 for x in levels), (n, seed, name, levels))   # up to tidying

    def test_every_home_is_a_tidy_setting_that_lies_in_its_own_part(self):
        for n, seed in ((12, 1), (12, 2), (4, 1), (1, 1)):
            division = parts.division(n, seed, 8)
            for k, p in enumerate(division):
                self.assertEqual(list(p["home"]), list(space.NAMES))
                self.assertEqual(space.check(p["home"]), p["home"])
                self.assertEqual(p["label"], space.line(p["home"]))
                self.assertEqual(parts.part_of(division, p["home"]), k)

    def test_random_settings_each_lie_in_one_part_and_no_part_is_tiny_or_huge(self):
        rng = random.Random(5)
        homes = [parts.position(p["home"]) for p in self.twelve]
        held = Counter()
        for _ in range(5000):
            s = space.draw(rng)
            nearest = sorted(math.dist(parts.position(s), h) for h in homes)
            self.assertLess(nearest[0], nearest[1])                                   # never a tie between two parts
            held[parts.part_of(self.twelve, s)] += 1
        self.assertEqual(sorted(held), list(range(12)))
        self.assertTrue(all(0.02 * 5000 <= n <= 0.20 * 5000 for n in held.values()), held)

    def test_operation_and_batch_size_do_not_count(self):
        home = self.twelve[3]["home"]
        for operation in space.CHOICES["operation"]:
            for batch in space.CHOICES["batch_size"]:
                self.assertEqual(parts.part_of(self.twelve, dict(home, operation=operation, batch_size=batch)), 3)

    def test_the_parts_are_numbered_farthest_first(self):
        for n, seed in ((12, 1), (12, 2), (4, 3)):
            places = [parts.position(p["home"]) for p in parts.division(n, seed, 8)]
            for k in range(1, n):
                def gap(j):
                    return min(math.dist(places[j], places[i]) for i in range(k))
                self.assertTrue(all(gap(k) >= gap(j) - 0.002 for j in range(k + 1, n)), (n, seed, k))   # up to tidying

    def test_with_twelve_parts_every_operation_and_batch_size_appears_once(self):
        pairs = Counter((p["home"]["operation"], p["home"]["batch_size"]) for p in self.twelve)
        self.assertEqual(set(pairs), {(o, b) for o in space.CHOICES["operation"] for b in space.CHOICES["batch_size"]})
        self.assertEqual(set(pairs.values()), {1})

    def test_a_reach_holds_home_and_ends_in_the_part(self):
        for n in (4, 12):
            division = parts.division(n, 1, 8)
            for k, p in enumerate(division):
                for name in parts.NUMBERS:
                    low, high = parts.reach(division, k, name)
                    self.assertTrue(low <= p["home"][name] <= high, (n, k, name))
                    for end, way in ((low, -1), (high, 1)):
                        self.assertEqual(space.check(dict(p["home"], **{name: end}))[name], end)      # tidy and in range
                        self.assertEqual(parts.part_of(division, dict(p["home"], **{name: end})), k)
                        beyond = parts.scale(name, end) + way * 0.01
                        if 0 <= beyond <= 1:                                     # not cut short: a little farther is not
                            self.assertNotEqual(parts.part_of(division, dict(p["home"], **{name: parts.unscale(name, beyond)})), k)

    def test_the_example_lines_lie_in_the_part(self):
        for n in (1, 4, 12):
            division = parts.division(n, 2, 8)
            for k, p in enumerate(division):
                first, second = (fields(line) for line in p["examples"])
                self.assertEqual(list(first), ["learning_rate"])
                self.assertEqual(list(second), ["operation", "weight_decay", "batch_size"])
                self.assertNotEqual(second["operation"], p["home"]["operation"])
                self.assertNotEqual(int(second["batch_size"]), p["home"]["batch_size"])
                for change in (first, second):
                    setting = space.check(dict(p["home"], **change))
                    self.assertNotEqual(setting, p["home"])
                    self.assertEqual(parts.part_of(division, setting), k, (n, k, change))

    def test_four_parts_and_one_part(self):
        four = parts.division(4, 1, 8)
        self.assertEqual(len(four), 4)
        self.assertEqual(sorted(parts.part_of(four, p["home"]) for p in four), [0, 1, 2, 3])
        one = parts.division(1, 1, 8)
        self.assertEqual(len(one), 1)
        for name in parts.NUMBERS:
            self.assertAlmostEqual(parts.scale(name, one[0]["home"][name]), 0.5, delta=0.002)     # the middle of the map
            self.assertEqual(parts.reach(one, 0, name), space.RANGES[name][:2])                  # which is all of it
        rng = random.Random(2)
        self.assertEqual({parts.part_of(one, space.draw(rng)) for _ in range(200)}, {0})
        self.assertIn("divided among the 1 researchers of this group", one[0]["brief"])

    def test_the_brief_of_a_part(self):
        p = self.twelve[2]
        reaches = "; ".join(f"{name} from {low:g} to {high:g}" for name in parts.NUMBERS
                            for low, high in [parts.reach(self.twelve, 2, name)])
        self.assertEqual(p["brief"], parts.BRIEF.format(n=12, number=3, home=space.line(p["home"]), reaches=reaches, runs=8))
        self.assertTrue(p["brief"].startswith("YOUR PART OF THE MAP\nThe map of settings is divided among the 12 researchers "
                                              "of this group, one part each, so that the group's runs cover the whole map"))
        self.assertIn("\n\nYou hold part 3. Its home setting is\n\n    " + space.line(p["home"]) + "\n\nIn your experiment files", p["brief"])
        self.assertIn(f"your part reaches: {reaches}. Changing several number settings at once shortens these reaches.", p["brief"])
        self.assertRegex(reaches, r"^fraction from [\d.]+ to [\d.]+; learning_rate from [\d.e-]+ to [\d.e-]+; "
                                  r"weight_decay from [\d.]+ to [\d.]+; init_scale from [\d.]+ to [\d.]+$")
        self.assertTrue(p["brief"].endswith("comes from your 8 runs. The other parts' runs reach you through `data`, and "
                                            "yours reach the others; `board` shows the whole map."))
        self.assertEqual(p["brief"].count("\n\n"), 4)


class PartTest(unittest.TestCase):
    """What an agent holding a part of the grokking map can run, through the lab (fake measurements)."""

    @classmethod
    def setUpClass(cls):
        cls.task = Grokking(train=measure.fake)
        cls.world = cls.task.build_world(1)
        cls.division = cls.task.division(cls.world, 12, 1)

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.record = Record(os.path.join(self.dir.name, "record.jsonl"))
        self.lab = Lab(self.task, self.world, Library(), self.record, self.dir.name)

    def tearDown(self):
        self.record.close()
        self.dir.cleanup()

    def agent(self, k):
        context = {"part": k, "division": self.division}
        return self.lab.agents[self.lab.admit(AgentSpec(k, group=k, role="part"), self.task.limits, context)]

    def test_what_a_line_does_not_name_stays_at_home(self):
        a, home = self.agent(4), self.division[4]["home"]
        lines = [[]] + [line.split() for line in self.division[4]["examples"]]
        out = self.lab.experiments(a, lines)
        self.assertEqual(out["left"], self.task.limits.experiments - 3)
        settings = [m["settings"] for m in self.lab.data(a)]
        self.assertEqual(settings, [home] + [space.check(dict(home, **fields(line))) for line in self.division[4]["examples"]])
        for text, s in zip(out["results"], settings):
            self.assertTrue(text.startswith(space.line(s) + ": "), text)
        self.assertEqual(self.record.of("refused"), [])

    def test_a_line_outside_the_part_is_refused_not_counted_and_recorded(self):
        a, other = self.agent(4), self.division[7]["home"]
        words = [f"{name}={other[name]:g}" for name in parts.NUMBERS]
        setting = dict(self.division[4]["home"], **{name: other[name] for name in parts.NUMBERS})
        message = (f"{space.line(setting)} lies in part 8 of the map, not in yours (part 5): its number settings are "
                   "nearer to that part's home than to yours. Nothing was run.")
        out = self.lab.experiments(a, [words, self.division[4]["examples"][0].split()])
        self.assertEqual(out["results"][0], "not run, not counted: " + message)
        self.assertFalse(out["results"][1].startswith("not run"))
        self.assertEqual(out["left"], self.task.limits.experiments - 1)
        self.assertEqual(len(self.record.of("experiment")), 1)
        self.assertEqual([without(e) for e in self.record.of("refused")],
                         [{"kind": "refused", "agent": "a4", "group": 4, "request": words, "error": message}])
        with self.assertRaises(ValueError) as refused:
            self.task.experiment(self.world, {"part": 4, "division": self.division}, words, [])
        self.assertEqual(str(refused.exception), message)
        self.assertEqual(self.task.experiment(self.world, {}, words, [])["data"]["settings"], dict(DEFAULTS, **{n: other[n] for n in parts.NUMBERS}))

    def test_operation_and_batch_size_are_free(self):
        context = {"part": 4, "division": self.division}
        for operation in space.CHOICES["operation"]:
            for batch in space.CHOICES["batch_size"]:
                got = self.task.experiment(self.world, context, [f"operation={operation}", f"batch_size={batch}"], [])
                self.assertEqual(got["data"]["settings"], dict(self.division[4]["home"], operation=operation, batch_size=batch))


class BriefTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task = Grokking(train=measure.fake)
        cls.world = cls.task.build_world(1)
        cls.division = cls.task.division(cls.world, 12, 1)

    def test_an_agent_with_a_part_starts_from_its_home_setting(self):
        part, standard = self.division[2], space.line(DEFAULTS)
        text = self.task.brief_for(self.world, {"part": 2, "division": self.division})
        self.assertIn("the settings it does not name stay at your home setting:\n\n    " + space.line(part["home"]) + "\n\nFor example\n\n"
                      + "\n".join("    " + e for e in part["examples"]) + "\n\nmakes two training runs, each at your home setting "
                      "except for what its line names. A result reads like\n\n    " + standard + ": grokked at step 1250", text)
        self.assertNotIn("the standard setting", text)
        back = (text.replace("your home setting", "the standard setting")
                .replace("    " + space.line(part["home"]) + "\n", "    " + standard + "\n")
                .replace("\n".join("    " + e for e in part["examples"]), "\n".join("    " + e for e in EXAMPLES)))
        self.assertEqual(back, self.task.brief(self.world))                       # and nothing else differs

    def test_an_agent_without_a_part_reads_the_standard_setting(self):
        text = self.task.brief(self.world)
        self.assertEqual(self.task.brief_for(self.world, {}), text)
        self.assertIn("the settings it does not name stay at the standard setting:\n\n    " + space.line(DEFAULTS) + "\n", text)
        self.assertIn("each at the standard setting except for what its line names", text)
        self.assertNotIn("home setting", text)

    def test_a_library_agent_reads_its_part_after_the_organizations_text(self):
        org = Library()
        spec = org.assign([AgentSpec(2)], [])[0]
        context = {"part": 2, "division": self.division}
        text = brief.compose(self.task, self.world, org, spec, self.task.limits, context, False)
        self.assertTrue(text.startswith(self.task.brief_for(self.world, context)))
        self.assertIn("\n\n" + TEXT + "\n\n" + self.division[2]["brief"] + "\n\n" + brief.GOAL_SEVERAL[:40], text)
        plain = brief.compose(self.task, self.world, OpenBoard(), AgentSpec(2), self.task.limits, {}, False)
        self.assertNotIn("YOUR PART OF THE MAP", plain)


class LibraryTest(unittest.TestCase):
    def test_registered_and_the_open_board_otherwise(self):
        self.assertIs(ORGANIZATIONS["library"], Library)
        org, board = Library(), OpenBoard()
        self.assertEqual([[asdict(s) for s in r] for r in org.schedule(Budget())], [[asdict(s) for s in r] for r in board.schedule(Budget())])
        self.assertEqual((org.board_title, org.board_rows, org.note_rows, org.board_once, org.verifier), ("", 8, 8, True, False))
        self.assertEqual((org.retests, board.retests), (True, False))
        self.assertEqual([org.divides(Budget(sessions=s)) for s in (12, 4, 6, 3)], [12, 4, 4, 0])
        self.assertEqual(board.divides(Budget()), 0)
        entry = {"kind": "submission", "id": 1, "agent": "a0", "group": 0, "practice": 1.0, "sha": "x"}
        self.assertTrue(org.can_see(AgentSpec(5, group=5), entry, [entry]) and org.lists(AgentSpec(5, group=5), entry, [entry]))
        self.assertFalse(org.waits(AgentSpec(5, group=5, role="part")))

    def test_the_text_is_saved_exactly(self):
        first, second = TEXT.split("\n\n")
        self.assertTrue(first.startswith("Other researchers are working on the same problem, and the group keeps its work in a library."))
        self.assertIn("`python3 lab.py data` gives you all of them, with who made each.", first)
        self.assertTrue(first.endswith("Look at the board before you start; the others will see your submissions and your hand-over note."))
        self.assertTrue(second.startswith("The library tests the programs itself. At the end of every round it scores every program again"))
        self.assertTrue(second.endswith("not by which measurements its author held, and not by what its author claims for it."))
        self.assertEqual(Library.text, TEXT)

    def test_each_agent_holds_the_part_of_its_index(self):
        org = Library()
        for r in org.schedule(Budget()):
            got = org.assign(list(r), [])
            self.assertEqual([(s.index, s.units, s.group, s.role, s.brief) for s in got], [(s.index, 1, s.index, "part", "") for s in r])

    def test_the_selection_is_the_top_of_the_last_retest(self):
        def retest(rnd, sid, score):
            return {"kind": "retest", "round": rnd, "id": sid, "ids": [sid], "score": score, "measurements": 8}

        def retested(rnd):
            return {"kind": "retested", "round": rnd, "programs": 3, "measurements": 8}
        org = Library()
        self.assertIsNone(org.select([]))
        self.assertIsNone(org.select([retest(0, 1, 5.0)]))                         # a round not re-tested to the end
        history = [retest(0, 1, 50.0), retest(0, 2, 10.0), retested(0)]
        self.assertEqual(org.select(history), 1)
        history += [retest(1, 3, 30.0), retest(1, 2, 30.0), retest(1, 1, 20.0), retested(1),
                    {"kind": "handover", "agent": "a5", "group": 5, "id": 1, "estimate": 99.0}]
        self.assertEqual(org.select(history), 2)                                    # the lowest id of equals; claims play no part
        self.assertEqual(org.select(history + [retest(2, 1, 90.0)]), 2)

    def history(self):
        """Mid-colony, as a round-two agent sees it: round one ended and was re-tested, round two has started."""
        division = {"kind": "division", "seed": 1, "parts": [{"label": f"setting {k}", "index": k} for k in range(12)]}
        starts = [{"kind": "session_start", "agent": f"a{i}", "round": i // 4, "group": i, "role": "part"} for i in range(8)]
        runs = [{"kind": "experiment", "agent": f"a{g}", "group": g, "tag": "runs"} for g in (0, 0, 1, 4, 4, 4)]
        return ([division] + starts[:4] + runs[:3] + [{"kind": "retested", "round": 0, "programs": 5, "measurements": 3}]
                + starts[4:] + [starts[5]] + runs[3:])                                # a5 resumed: it starts twice

    def test_the_map_page_of_a_round_two_agent(self):
        page = Library().front_page(AgentSpec(5, group=5, role="part"), self.history()).splitlines()
        self.assertEqual(page[:3], ["THE MAP (the lab computes the counts)", "part  held by  measurements  home",
                                    "1     a0       2             setting 0"])
        self.assertEqual(page[3], "2     a1       1             setting 1")
        self.assertEqual(page[6:8], ["5     a4       3             setting 4", "6*    a5       0             setting 5"])
        self.assertEqual(page[10], "9     -        0             setting 8")
        self.assertEqual(page[13], "12    -        0             setting 11")
        self.assertEqual(page[14:], ["* your part", "Programs below carry their latest test: after round 1 the library "
                                                    "tested 5 programs on 3 measurements."])

    def test_the_map_page_before_any_round_has_ended(self):
        history = [e for e in self.history() if e["kind"] != "retested" and e.get("round", 0) == 0 and e["kind"] != "experiment"]
        page = Library().front_page(AgentSpec(1, group=1, role="part"), history).splitlines()
        self.assertEqual(page[3], "2*    a1       0             setting 1")
        self.assertEqual(page[7], "6     -        0             setting 5")
        self.assertEqual(page[-1], "No round has ended yet: the scores below are the tests made when each program was submitted.")


class RetestTest(unittest.TestCase):
    """The lab's re-tests, board and hand-over of a re-testing organization, on the stub task (no Docker). The stub's
    practice score is the program's SCORE plus the number of measurements stored with it."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask()
        self.world = self.task.build_world(1)
        self.record = Record(os.path.join(self.dir.name, "record.jsonl"))
        self.lab = Lab(self.task, self.world, Library(), self.record, self.dir.name)

    def tearDown(self):
        self.record.close()
        self.dir.cleanup()

    def agent(self, index, lab=None):
        lab = lab or self.lab
        return lab.agents[lab.admit(AgentSpec(index, group=index, role="part"), self.task.limits, {})]

    def three_programs(self, lab=None):
        """a0 measures twice and submits program 1 (12); a1 measures once more and submits the same text (program 2, 13);
        a2 submits another text (program 3, 8)."""
        lab = lab or self.lab
        a, b, c = self.agent(0, lab), self.agent(1, lab), self.agent(2, lab)
        lab.experiments(a, [["gauge", "1"], ["dial", "2"]])
        lab.submit(a, program(10), "ten")
        lab.experiments(b, [["gauge", "3"]])
        lab.submit(b, program(10), "ten again")
        lab.submit(c, program(5), "five")
        return a, b, c

    def flaky(self, failures):
        """The stub's practice scoring fails by the lab's fault so many times before it works again."""
        left, evaluate = [failures], self.task.evaluate

        def flaky_evaluate(world, folder, which):
            if which == "practice" and left[0]:
                left[0] -= 1
                raise SandboxError("the stub lab failed")
            return evaluate(world, folder, which)
        return mock.patch.object(self.task, "evaluate", flaky_evaluate)

    def test_the_pool_is_every_measurement_of_the_colony(self):
        self.three_programs()
        self.assertEqual(self.lab.pool(), [{"request": ["gauge", "1"], "by": "a0", "n": 1}, {"request": ["dial", "2"], "by": "a0", "n": 2},
                                           {"request": ["gauge", "3"], "by": "a1", "n": 3}])
        self.assertEqual(self.lab.pool(), self.lab.data(self.agent(5)))

    def test_each_different_program_is_scored_once_a_round_on_the_pool(self):
        self.three_programs()
        self.lab.experiments(self.agent(3), [["gauge", "4"]])
        before = Counter(self.task.calls)
        done = self.lab.retest(0)
        self.assertEqual(without(done), {"kind": "retested", "round": 0, "programs": 2, "measurements": 4})
        tests = sorted(self.record.of("retest"), key=lambda e: e["id"])
        self.assertEqual([(e["round"], e["id"], e["ids"], e["score"], e["measurements"], e["secret"]["held"]) for e in tests],
                         [(0, 1, [1, 2], 14.0, 4, 14.123), (0, 3, [3], 9.0, 4, 9.123)])   # identical texts share one test
        self.assertEqual(self.task.calls - before, Counter({"practice": 2, "held": 2}))
        self.assertNotIn("secret", json.dumps(self.record.public()))
        self.assertEqual(sorted(os.listdir(self.dir.name)), ["record.jsonl", "subs"])     # the folders it scored in are gone
        self.lab.retest(1)
        self.assertEqual(Counter(e["round"] for e in self.record.of("retest")), Counter({0: 2, 1: 2}))

    def test_a_retest_resumes_without_repeating(self):
        self.three_programs()
        self.record.append({"kind": "retest", "round": 0, "id": 1, "ids": [1, 2], "score": 0.5, "measurements": 3, "log": {},
                            "seconds": 0.0, "secret": {"held": 0.5, "log": {}}})        # cut off after its first program
        before = Counter(self.task.calls)
        done = self.lab.retest(0)
        self.assertEqual(self.task.calls - before, Counter({"practice": 1, "held": 1}))
        self.assertEqual(sorted((e["id"], e["score"]) for e in self.record.of("retest")), [(1, 0.5), (3, 8.0)])
        self.assertEqual(done["programs"], 2)
        self.record.close()
        self.record = Record(self.record.path)                                         # and after a restart
        lab = Lab(self.task, self.world, Library(), self.record, self.dir.name)
        before = Counter(self.task.calls)
        self.assertEqual(lab.retest(0), done)
        self.assertEqual((self.task.calls - before, len(self.record.of("retested"))), (Counter(), 1))

    def test_a_program_the_lab_fails_on_twice_goes_without_a_retest_that_round(self):
        self.lab.submit(self.agent(0), program(10), "ten")
        with self.flaky(1):
            self.assertEqual(self.lab.retest(0)["programs"], 1)
        with self.flaky(2):
            self.assertEqual(self.lab.retest(1)["programs"], 0)
        self.assertEqual([(e["id"], e["retest"]) for e in self.record.of("sandbox_failure")], [(1, 0), (1, 1), (1, 1)])
        self.assertEqual([e["round"] for e in self.record.of("retest")], [0])

    def test_a_task_without_experiments_cannot_be_retested(self):
        class NoExperiments(StubTask):
            limits = Limits(submissions=10, experiments=0, timeout=60)
        with self.assertRaisesRegex(ValueError, "no experiments"):
            Lab(NoExperiments(), self.world, Library(), self.record, self.dir.name).retest(0)

    def rows(self, out):
        return [(p["id"], p["score"], p["checked_on"]) for p in out["programs"]]

    def test_the_board_shows_each_program_at_its_latest_retest(self):
        a, b, c = self.three_programs()
        # before any re-test: each program's own test, made on the data stored with it; one text is listed once
        self.assertEqual(self.rows(self.lab.board(a)), [(2, 13.0, 3), (3, 8.0, 3)])
        self.lab.experiments(c, [["gauge"]] * 3)
        self.lab.retest(0)
        self.lab.submit(c, program(9), "nine")                                        # 9 + 6, not re-tested yet
        self.assertEqual(self.rows(self.lab.board(a)), [(1, 16.0, 6), (4, 15.0, 6), (3, 11.0, 6)])
        self.assertEqual(self.lab.fetch(b, 3)["score"], 11.0)
        self.lab.experiments(self.agent(3), [["dial"], ["dial"]])
        self.lab.retest(1)
        out = self.lab.board(a)
        self.assertEqual(self.rows(out), [(1, 18.0, 8), (4, 17.0, 8), (3, 13.0, 8)])
        self.assertEqual(self.lab.fetch(b, 2)["score"], 18.0)
        self.assertIn("after round 2 the library tested 3 programs on 8 measurements.", out["page"])

    def test_the_open_board_is_unchanged(self):
        lab = Lab(self.task, self.world, OpenBoard(), self.record, self.dir.name)
        a, b, c = self.three_programs(lab)
        out = lab.board(a)
        self.assertEqual([(p["id"], p["score"]) for p in out["programs"]], [(2, 13.0), (1, 12.0), (3, 8.0)])   # by text and data
        self.assertEqual({tuple(sorted(p)) for p in out["programs"]}, {("by", "id", "lines", "note", "score")})
        self.assertNotIn("page", out)
        self.assertEqual(lab.fetch(b, 1)["score"], 12.0)

    def test_adopt_makes_a_submission_loaded_with_every_measurement(self):
        a, b, c = self.three_programs()
        self.assertEqual(self.lab.adopt(3), 4)
        sub = without(self.record.of("submission")[-1], "seconds", "log", "sha", "tag")
        three = self.record.of("submission")[2]
        self.assertEqual(sub, {"kind": "submission", "id": 4, "agent": "lab", "group": None,
                               "note": "program 3 by a2, loaded with all 3 measurements", "practice": 8.0, "lines": 6,
                               "secret": {"held": 8.123, "log": {}}, "code_sha": three["code_sha"], "measurements": 3, "adopted": 3})
        with open(os.path.join(self.lab.program_folder(4), "data.json")) as f:
            self.assertEqual(json.load(f), self.lab.pool())
        with open(os.path.join(self.lab.program_folder(4), "program.py")) as f:
            self.assertEqual(f.read(), program(5))
        self.assertEqual(self.lab.adopt(3), 4)                                        # the same again: nothing new
        self.assertEqual(len(self.record.of("submission")), 4)
        self.lab.experiments(c, [["gauge"]])
        self.assertEqual(self.lab.adopt(3), 5)                                        # a measurement more: a new copy
        self.assertEqual(Lab(self.task, self.world, Library(), self.record, self.dir.name).adopt(3), 5)
        self.assertEqual(scoring.scores(self.record.events + [{"kind": "selection", "id": 5}])["delivered"], 9.123)

    def test_adopt_tries_a_lab_failure_three_times_more(self):
        self.three_programs()
        with self.flaky(3):
            self.assertEqual(self.lab.adopt(1), 4)
        self.assertEqual([e["adopt"] for e in self.record.of("sandbox_failure")], [1, 1, 1])
        with self.flaky(4), self.assertRaises(SandboxError):
            self.lab.adopt(3)
        self.assertEqual(len(self.record.of("submission")), 4)

    def test_the_agent_tool_says_how_many_measurements_a_score_was_checked_on(self):
        a, b, c = self.three_programs()
        self.lab.retest(0)
        server, url = serve(self.lab)
        try:
            folder = os.path.join(self.dir.name, "agent")
            os.makedirs(folder)
            shutil.copy(TOOL, folder)
            with open(os.path.join(folder, ".lab"), "w") as f:
                json.dump({"url": url, "token": self.lab.admit(AgentSpec(5, group=5), self.task.limits, {}), "cases": "cases",
                           "commands": ["submit", "board", "fetch", "handover", "status", "experiment", "data"]}, f)
            shown = subprocess.run([sys.executable, "lab.py", "board"], cwd=folder, capture_output=True, text=True).stdout
        finally:
            server.shutdown()
            server.server_close()
        self.assertIn("\nprogram 1  practice score 13.0 (checked on 3 measurements)  by a0  (6 lines): ten\n"
                      "program 3  practice score 8.0 (checked on 3 measurements)  by a2  (6 lines): five\n", shown)
        self.assertEqual(re.findall(r"program (\d+)  practice score (-?[\d.]+)", shown), [("1", "13.0"), ("3", "8.0")])  # the stand-ins'


class ColonyTest(unittest.TestCase):
    """Colonies on the stub task, whose map divides into parts that are only names (no Docker)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.task = StubTask()
        self.agent = agents.ScriptedAgent(self.task.fake_agent)

    def tearDown(self):
        self.dir.cleanup()

    def colony(self, org, folder=None, division=1, task=None):
        folder = folder or os.path.join(self.dir.name, "run", "stub", org.name, "w0")
        end = run_colony(task or self.task, org, "w0", self.task.build_world(1), self.agent, folder,
                         os.path.join(self.dir.name, "work", org.name), log=lambda line: None, division=division)
        return end, read(os.path.join(folder, "record.jsonl")), folder

    def test_a_library_colony_hands_over_the_top_of_the_last_retest_loaded_with_every_measurement(self):
        end, events, folder = self.colony(Library())
        kinds = Counter(e["kind"] for e in events)
        self.assertEqual((kinds["session_end"], kinds["handover"], kinds["retested"], kinds["selection"]), (12, 12, 3, 1))
        self.assertEqual(next(e for e in events if e["kind"] == "colony_start")["division"], 1)
        self.assertEqual(without(next(e for e in events if e["kind"] == "division")),
                         {"kind": "division", "seed": 1, "parts": [{"label": f"part {k + 1} of seed 1", "index": k} for k in range(12)]})
        self.assertEqual({e["agent"]: e["group"] for e in events if e["kind"] == "session_start"}, {f"a{i}": i for i in range(12)})
        with open(os.path.join(folder, "sessions", "a5.json")) as f:
            self.assertIn(TEXT + "\n\nYou hold part 6 of 12.\n\n", json.load(f)["brief"])
        order = [(e["kind"], e["round"]) for e in events if e["kind"] in ("retested", "round_end")]
        self.assertEqual(order, [("retested", 0), ("round_end", 0), ("retested", 1), ("round_end", 1), ("retested", 2), ("round_end", 2)])
        subs = [e for e in events if e["kind"] == "submission"]
        for r in range(3):
            texts = {s["code_sha"] for s in subs if s["agent"] != "lab" and int(s["agent"][1:]) // 4 <= r}
            self.assertEqual(sum(e["kind"] == "retest" and e["round"] == r for e in events), len(texts), r)
        last = [e for e in events if e["kind"] == "retest" and e["round"] == 2]
        top = max(last, key=lambda e: (e["score"], -e["id"]))
        chosen = next(s for s in subs if s["id"] == end["selected"])
        self.assertEqual((chosen["agent"], chosen["group"], chosen["adopted"], chosen["measurements"]), ("lab", None, top["id"], 0))
        self.assertEqual(end["delivered"], chosen["secret"]["held"])
        self.assertEqual(scoring.process(events)["sessions"], 12)                    # the lab's submission had no session
        self.assertIn("library", report(os.path.join(self.dir.name, "run")))

    def test_a_library_colony_resumes_without_repeating(self):
        end, events, folder = self.colony(Library())
        with open(os.path.join(folder, "record.jsonl")) as f:
            before = f.read()
        self.assertEqual(self.colony(Library(), folder)[0], end)
        with open(os.path.join(folder, "record.jsonl")) as f:
            self.assertEqual(f.read(), before)
        cut = next(i for i, e in enumerate(events) if e["kind"] == "retest" and e["round"] == 1) + 1   # within round 1's re-test
        again = os.path.join(self.dir.name, "cut")
        shutil.copytree(os.path.join(folder, "subs"), os.path.join(again, "subs"))
        with open(os.path.join(again, "record.jsonl"), "w") as f:
            f.writelines(json.dumps(e) + "\n" for e in events[:cut])
        end, after, _ = self.colony(Library(), again)
        self.assertEqual(set(Counter((e["round"], e["id"]) for e in after if e["kind"] == "retest").values()), {1})
        kinds = Counter(e["kind"] for e in after)
        self.assertEqual((kinds["session_end"], kinds["retested"], kinds["division"], kinds["selection"]), (12, 3, 1, 1))
        self.assertEqual(sum(e["kind"] == "submission" and e["agent"] == "lab" for e in after), 1)
        with self.assertRaisesRegex(ValueError, "different colony"):
            self.colony(Library(), folder, division=2)

    def test_a_resumed_colony_must_divide_the_map_as_it_was_divided(self):
        class Renamed(StubTask):
            def division(self, world, n, seed):
                return [dict(p, label=p["label"].upper()) for p in super().division(world, n, seed)]
        end, events, folder = self.colony(Library())
        with self.assertRaisesRegex(ValueError, "another division of the map"):
            self.colony(Library(), folder, task=Renamed())

    def test_an_agent_without_a_part_is_refused(self):
        class Unassigned(Library):
            def assign(self, specs, history):
                return specs
        with self.assertRaisesRegex(ValueError, "every agent's group must be its part, a whole number from 0 to 11"):
            self.colony(Unassigned())
        record = Record(os.path.join(self.dir.name, "record.jsonl"))
        try:
            for group in (4, -1, "0", None):
                with self.assertRaisesRegex(ValueError, "must be its part"):
                    _assigned(Unassigned(), [AgentSpec(0, group=group)], 0, record, 4)
            self.assertEqual(_assigned(Unassigned(), [AgentSpec(0, group=3)], 0, record, 4), [AgentSpec(0, group=3)])
            self.assertEqual(_assigned(Unassigned(), [AgentSpec(0)], 0, record), [AgentSpec(0)])        # a map not divided
            self.assertEqual(record.of("assignment"), [])
        finally:
            record.close()

    def test_an_open_board_colony_has_no_map_and_no_retests_and_resumes(self):
        end, events, folder = self.colony(OpenBoard(), division=7)
        kinds = Counter(e["kind"] for e in events)
        self.assertEqual([kinds[k] for k in ("division", "retest", "retested", "assignment")], [0, 0, 0, 0])
        self.assertNotIn("division", next(e for e in events if e["kind"] == "colony_start"))
        self.assertFalse(any("adopted" in e for e in events))
        self.assertEqual({e["group"] for e in events if e["kind"] == "session_start"}, {None})
        with open(os.path.join(folder, "sessions", "a5.json")) as f:
            self.assertNotIn("You hold part", json.load(f)["brief"])
        with open(os.path.join(folder, "record.jsonl")) as f:
            before = f.read()
        self.colony(OpenBoard(), folder)
        with open(os.path.join(folder, "record.jsonl")) as f:
            self.assertEqual(f.read(), before)


class CommandsTest(unittest.TestCase):
    """`python3 -m orgbench run` with organizations that divide the map, with run_colony replaced."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.worlds = os.path.join(self.dir.name, "worlds")
        for task, world in (("workshop", {}), ("grokking", {"fake": True})):
            os.makedirs(os.path.join(self.worlds, task))
            with open(os.path.join(self.worlds, task, "w.json"), "w") as f:
                json.dump(world, f)

    def tearDown(self):
        self.dir.cleanup()

    def run_command(self, task, orgs, *extra):
        """(what it printed, [(organization, division seed)] of the colonies it started)."""
        started = []

        def colony(task, org, name, world, agent, folder, work, budget, log, division):
            started.append((org.name, division))
            return {"delivered": 0.0, "best_produced": 0.0}
        args = ["run", "--task", task, "--orgs", orgs, "--worlds", "w", "--agent", "scripted", "--out", os.path.join(self.dir.name, "out"),
                "--work", os.path.join(self.dir.name, "work"), "--worlds-dir", self.worlds, *extra]
        with mock.patch("orgbench.cli.run_colony", side_effect=colony), mock.patch.dict(os.environ, {FAKE: "1"}), \
                mock.patch("orgbench.children.stop_all"), mock.patch("signal.signal"), redirect_stdout(io.StringIO()) as out:
            main(args)                                     # stop_all would refuse every later child process of this test run
        return out.getvalue(), started

    def test_every_organization_leaves_out_those_that_divide_a_task_without_a_map(self):
        printed, started = self.run_command("workshop", "all")
        self.assertEqual(printed.splitlines()[0], "leaving out library: workshop has no map to divide")
        self.assertEqual(sorted(started), sorted((o, 1) for o in ORGANIZATIONS if o != "library"))
        printed, started = self.run_command("grokking", "all", "--division", "3")
        self.assertEqual(sorted(started), sorted((o, 3) for o in ORGANIZATIONS))
        self.assertNotIn("leaving out", printed)

    def test_naming_one_on_a_task_without_a_map_stops_with_a_reason(self):
        with self.assertRaises(SystemExit) as stop:
            self.run_command("workshop", "open_board,library")
        self.assertEqual(str(stop.exception.code), "workshop has no map to divide, and these organizations divide it: library")
        self.assertEqual(self.run_command("workshop", "open_board")[1], [("open_board", 1)])

    def test_the_division_seed_is_an_option(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            main(["run", "--help"])
        self.assertIn("seed of the division of the map, for organizations that divide", " ".join(out.getvalue().split()))
        self.assertEqual(self.run_command("grokking", "library", "--division", "2")[1], [("library", 2)])


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class GrokkingColonyTest(unittest.TestCase):
    def test_a_library_colony_of_four_runs_from_the_command_line_each_agent_inside_its_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            worlds, out = os.path.join(tmp, "worlds"), os.path.join(tmp, "out")
            os.makedirs(os.path.join(worlds, "grokking"))
            world = Grokking(train=measure.fake).build_world(1)
            with open(os.path.join(worlds, "grokking", "w.json"), "w") as f:
                json.dump(world, f)
            command = [sys.executable, "-m", "orgbench", "run", "--task", "grokking", "--orgs", "library", "--worlds", "w",
                       "--agent", "scripted", "--out", out, "--work", os.path.join(tmp, "work"), "--worlds-dir", worlds,
                       "--sessions", "4", "--division", "2"]
            env = dict(os.environ, **{FAKE: "1"})
            first = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("grokking/library/w retest (round 0): ", first.stdout)
            path = os.path.join(out, "grokking", "library", "w", "record.jsonl")
            events = read(path)
            division = Grokking(train=measure.fake).division(world, 4, 2)
            start = next(e for e in events if e["kind"] == "colony_start")
            self.assertEqual((start["division"], start["budget"]["sessions"]), (2, 4))
            self.assertEqual(next(e for e in events if e["kind"] == "division")["parts"],
                             [dict({k: v for k, v in p.items() if k != "brief"}, index=i) for i, p in enumerate(division)])
            for i in range(4):
                runs = [e for e in events if e["kind"] == "experiment" and e["agent"] == f"a{i}"]
                self.assertEqual(len(runs), 8, i)
                self.assertEqual({(e["group"], parts.part_of(division, e["result"]["data"]["settings"])) for e in runs}, {(i, i)})
                for e in (e for e in events if e["kind"] == "refused" and e["agent"] == f"a{i}"):
                    self.assertIn(f"of the map, not in yours (part {i + 1})", e["error"])
            kinds = Counter(e["kind"] for e in events)
            self.assertEqual((kinds["session_end"], kinds["handover"], kinds["retested"], kinds["colony_end"]), (4, 4, 1, 1))
            self.assertTrue(all(e["exit"] == 0 for e in events if e["kind"] == "session_end"))
            end = next(e for e in events if e["kind"] == "colony_end")
            chosen = next(e for e in events if e["kind"] == "submission" and e["id"] == end["selected"])
            self.assertEqual((chosen["agent"], chosen["measurements"]), ("lab", 32))
            self.assertEqual(end["delivered"], chosen["secret"]["held"])
            with open(path) as f:
                before = f.read()
            second = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(second.returncode, 0, second.stderr)
            with open(path) as f:
                self.assertEqual(f.read(), before)


if __name__ == "__main__":
    unittest.main()
