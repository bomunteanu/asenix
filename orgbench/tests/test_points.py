import json
import math
import os
import random
import re
import shutil
import tempfile
import unittest
from collections import Counter
from dataclasses import replace

from orgbench import agents
from orgbench.organization import Budget
from orgbench.organizations import ORGANIZATIONS
from orgbench.record import read
from orgbench.runner import run_colony
from orgbench.tasks.points import Points
from orgbench.tasks.points import geometry
from orgbench import sandbox
from orgbench.tasks.points.records import BEST, PROVEN, RADIUS
from orgbench.tests.test_workshop import docker_ready


class QuickPoints(Points):
    """The same task with a 2-second CPU limit, so that a program that never stops is cut off quickly."""
    limits = replace(Points.limits, cpu_seconds=2.0)

    def wall_seconds(self):
        return 4


class GeometryTest(unittest.TestCase):
    def test_the_grid_and_its_smallest_distance(self):
        for n, k in ((20, 5), (30, 6), (40, 7), (60, 8)):     # the geometry works for any n
            points = geometry.grid(n)
            self.assertEqual(len(points), n)
            m, pair = geometry.smallest(points)
            self.assertAlmostEqual(m, 1 / (k - 1), places=12)
            self.assertAlmostEqual(math.dist(points[pair[0]], points[pair[1]]), m, places=15)
        self.assertEqual(geometry.smallest([[0, 0], [1, 1], [0.5, 0.5], [0.6, 0.5]]), (0.09999999999999998, (2, 3)))

    def test_clamping_moves_coordinates_to_the_edge_and_counts_them(self):
        self.assertEqual(geometry.clamp([[-0.5, 0.5], [1.2, 2.0], [0.3, 0.3]]), ([[0.0, 0.5], [1.0, 1.0], [0.3, 0.3]], 3))

    def test_what_counts_as_an_arrangement(self):
        ok, why = geometry.validate([[0, 1], [0.5, 10 ** 400], [-3, 0.25]], 3)
        self.assertIsNone(why)
        self.assertEqual(geometry.clamp(ok), ([[0.0, 1.0], [0.5, 1.0], [0.0, 0.25]], 2))
        bad = {"a dict": {"x": 1}, "None": None, "a string": "points", "a number": 3.0,
               "too few": [[0.1, 0.1]] * 2, "too many": [[0.1, 0.1]] * 4, "a triple": [[0.1, 0.1, 0.1]] * 3,
               "a single number per point": [0.1, 0.2, 0.3], "a bool": [[True, 0.1]] + [[0.1, 0.1]] * 2,
               "a string coordinate": [["0.1", 0.1]] + [[0.1, 0.1]] * 2, "a None coordinate": [[None, 0.1]] * 3,
               "NaN": [[float("nan"), 0.1]] + [[0.1, 0.1]] * 2, "infinity": [[0.1, float("inf")]] * 3,
               "minus infinity": [[float("-inf"), 0.1]] * 3}
        for what, obj in bad.items():
            points, why = geometry.validate(obj, 3)
            self.assertIsNone(points, what)
            self.assertTrue(why, what)

    def test_the_signature_ignores_symmetry_and_order(self):
        rng = random.Random(7)
        points, _ = geometry.clamp([[rng.uniform(-0.1, 1.1), rng.uniform(-0.1, 1.1)] for _ in range(30)])
        m = geometry.smallest(points)[0]
        want = geometry.signature(points, m)
        maps = [lambda x, y: (x, y), lambda x, y: (1 - x, y), lambda x, y: (x, 1 - y), lambda x, y: (1 - x, 1 - y),
                lambda x, y: (y, x), lambda x, y: (1 - y, x), lambda x, y: (y, 1 - x), lambda x, y: (1 - y, 1 - x)]
        for f in maps:
            moved = [list(f(x, y)) for x, y in points]
            rng.shuffle(moved)
            self.assertEqual(geometry.signature(moved, geometry.smallest(moved)[0]), want)
        self.assertRegex(want, r"^0\.\d{5}/\d+/\d+$")


class WorldTest(unittest.TestCase):
    def test_a_world_for_every_n_of_the_table(self):
        task = Points()
        self.assertEqual(sorted(PROVEN), list(range(20, 31)) + [36])
        self.assertEqual(sorted(BEST), sorted(RADIUS))
        for n, r in RADIUS.items():                      # the table's two columns agree: no mistyped digit
            self.assertAlmostEqual(2 * r / (1 - 2 * r), BEST[n], delta=2e-11, msg=n)
        for n, best in BEST.items():
            if n in PROVEN:                              # the brief says the best is unknown: refused
                with self.assertRaisesRegex(ValueError, "is proven"):
                    task.build_world(n)
                continue
            world = task.build_world(n)
            self.assertEqual(world, task.build_world(n))
            self.assertEqual((world["seed"], world["n"], world["best"], world["sets"]), (n, n, best, {"held": [{"id": "arrangement"}]}))
            self.assertEqual(world["start"], geometry.smallest(geometry.grid(n))[0])
            self.assertLess(world["start"], best)
        for n in (19, 61, 0, "40"):
            with self.assertRaises(ValueError):
                task.build_world(n)

    def test_the_score_scale(self):
        task = Points()
        world = task.build_world(40)
        self.assertEqual(task.score(world, world["start"]), 0.0)
        self.assertEqual(task.score(world, world["best"]), 100.0)
        self.assertGreater(task.score(world, world["best"] + 0.001), 100.0)
        self.assertEqual(task.score(world, 0.01), -100.0)
        self.assertEqual(task.score(world, None), -100.0)
        self.assertEqual(task.rescore(world, "held", [world["best"]], [0]), 100.0)

    def test_the_brief_formats(self):
        task = Points()
        world = task.build_world(47)
        text = task.brief(world)
        self.assertNotRegex(text, r"\{[a-z]+\}")
        for piece in ("Place 47 points", f"{BEST[47]:.12f}", f"smallest distance of {world['start']:.6f}", "It gets 20 CPU seconds"):
            self.assertIn(piece, text)


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_program(self, code, task=None, n=31, which="practice"):
        task = task or Points()
        world = task.build_world(n)
        folder = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(folder, "construct.py"), "w") as f:
            f.write(code)
        return task.evaluate(world, folder, which), folder, task, world

    def test_the_starting_program_scores_exactly_zero(self):
        task = Points()
        world = task.build_world(31)
        got = self.run_program(task.starting_files(world)["construct.py"])[0]
        self.assertEqual(got.score, 0.0)
        self.assertTrue(got.log["valid"])
        self.assertIn(f"smallest distance {world['start']:.12f}, between points", got.feedback)
        arrangement = json.loads(re.search(r"arrangement returned: (.*)", got.feedback).group(1))
        self.assertEqual(arrangement, geometry.grid(31))         # pasting it back reproduces the score exactly

    def test_the_kept_arrangement_is_scored_and_the_program_never_run_again(self):
        code = "import random\ndef construct():\n    return [[random.random(), random.random()] for _ in range(31)]\n"
        practice, folder, task, world = self.run_program(code)
        with open(os.path.join(folder, "result.json")) as f:
            kept = json.load(f)
        self.assertEqual(sorted(kept), ["m", "pair", "points", "problem", "valid"])
        for which in ("held", "verify", "held"):
            again = task.evaluate(world, folder, which)
            self.assertEqual((again.score, again.values, again.log["signature"]), (practice.score, practice.values, practice.log["signature"]))
            self.assertIsNone(again.log["cpu"])               # not run: no CPU was used
        self.assertEqual(kept["m"], practice.log["m"])

    def test_a_program_that_never_stops_is_cut_off(self):
        got = self.run_program("def construct():\n    while True:\n        pass\n", task=QuickPoints())[0]
        self.assertEqual(got.score, -100.0)
        self.assertIn("ran out of time", got.feedback)

    def test_a_run_given_up_on_the_clock_is_the_labs_failure(self):
        with self.assertRaisesRegex(sandbox.SandboxError, "given up after 4 seconds"):
            self.run_program("import time\ndef construct():\n    time.sleep(60)\n", task=QuickPoints(), n=31)

    def test_a_failed_run_scores_minus_100_and_says_why(self):
        cases = {"raise ValueError('no luck here')": "raised ValueError: no luck here",
                 "return {(0.1, 0.1)}": "construct() returned a set, which is not a list of 31 pairs",
                 "return [[float('nan'), 0.5]] * 31": "not finite",
                 "return [[0.5, 0.5]] * 29": "returned 29 items, not 31",
                 "import os; os._exit(3)": "stopped (exit 3)"}
        for body, why in cases.items():
            got = self.run_program(f"def construct():\n    {body}\n")[0]
            self.assertEqual(got.score, -100.0, body)
            self.assertFalse(got.log["valid"], body)
            self.assertIn(why, got.feedback, body)

    def test_printing_is_capped(self):
        got = self.run_program("def construct():\n    print('x' * 5000)\n    return [[i / 30, 0.5] for i in range(31)]\n")[0]
        printed = got.feedback.split("what your program printed (first 1500 characters):\n")[1]
        self.assertEqual(printed, "x" * 1500)

    def test_a_scripted_colony(self):
        task = Points()
        world = task.build_world(31)
        folder = os.path.join(self.tmp, "colony")
        run_colony(task, ORGANIZATIONS["open_board"](), "seed31", world, agents.ScriptedAgent(task.fake_agent), folder,
                   os.path.join(self.tmp, "work"), budget=Budget(sessions=8), log=lambda line: None)
        events = read(os.path.join(folder, "record.jsonl"))
        kinds = Counter(e["kind"] for e in events)
        subs = [e for e in events if e["kind"] == "submission"]
        self.assertEqual((kinds["session_end"], kinds["handover"], len(subs), kinds["colony_end"]), (8, 8, 16, 1))
        for s in subs:
            self.assertEqual(s["practice"], s["secret"]["held"])
            self.assertTrue(s["tag"])
        self.assertGreater(kinds["fetch"], 0)
        self.assertGreaterEqual(max(s["practice"] for s in subs), 0.0)
