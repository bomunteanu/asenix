import json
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
from orgbench.tasks.sequences import Sequences
from orgbench.tasks.sequences import labs
from orgbench import sandbox
from orgbench.tasks.sequences.records import BEST, PUBLISHED
from orgbench.tests.test_workshop import docker_ready


class QuickSequences(Sequences):
    """The same task with a 2-second CPU limit, so that a program that never stops is cut off quickly."""
    limits = replace(Sequences.limits, cpu_seconds=2.0)

    def wall_seconds(self):
        return 4


def signs(s):
    """A sequence from its + and - text."""
    return [1 if c == "+" else -1 for c in s]


def slow_energy(seq):
    """The energy written out as defined: C_k = sum over i = 0..n-k-1 of s[i]*s[i+k], E = sum over k = 1..n-1 of C_k^2."""
    n = len(seq)
    return sum(sum(seq[i] * seq[i + k] for i in range(n - k)) ** 2 for k in range(1, n))


class LabsTest(unittest.TestCase):
    def test_the_energy_on_known_cases(self):
        barker13 = signs("+++++--++-+-+")
        self.assertEqual(labs.energy(barker13), 6)                  # every C_k is 0 or 1, and six of them are 1
        self.assertEqual(labs.merit(13, 6), 169 / 12)
        self.assertEqual(labs.energy([1]), 0)
        self.assertEqual(labs.energy([1, 1]), 1)
        self.assertEqual(labs.energy([1, 1, 1]), 5)                 # C_1 = 2, C_2 = 1
        self.assertEqual(labs.energy([1] * 10), sum(k * k for k in range(1, 10)))
        self.assertEqual(labs.energy([1, -1] * 5), sum(k * k for k in range(1, 10)))
        rng = random.Random(7)
        for n in (2, 3, 13, 50, 109):
            seq = [rng.choice((1, -1)) for _ in range(n)]
            self.assertEqual(labs.energy(seq), slow_energy(seq), n)

    def test_the_starting_pattern(self):
        self.assertEqual(labs.text(labs.start(15)), "+--+++----+++++")
        self.assertEqual(labs.start(1), [1])
        for n in BEST:
            self.assertEqual(len(labs.start(n)), n)

    def test_what_counts_as_a_sequence(self):
        self.assertEqual(labs.validate([1, -1, -1], 3), ([1, -1, -1], None))
        self.assertEqual(labs.validate("+--", 3), ([1, -1, -1], None))
        self.assertEqual(labs.text([1, -1, -1]), "+--")
        bad = {"a dict": {"x": 1}, "None": None, "a number": 3, "a tuple-like pair": [[1, -1]] * 3,
               "too few": [1, -1], "too many": [1, -1, 1, 1], "a zero": [1, 0, -1], "a two": [1, 2, -1],
               "a bool": [True, -1, 1], "a float": [1.0, -1, 1], "a minus float": [1, -1.0, 1],
               "a string item": ["+", -1, 1], "a None item": [None, 1, 1], "a short string": "+-",
               "a long string": "+-+-", "a wrong character": "+0-", "a space": "+ -", "numbers as text": "1-1",
               "an empty string": "", "an empty list": []}
        for what, obj in bad.items():
            seq, why = labs.validate(obj, 3)
            self.assertIsNone(seq, what)
            self.assertTrue(why, what)
        self.assertEqual(labs.validate([1, 2, -1], 3)[1], "item 1 is an int (2), not 1 or -1")
        self.assertEqual(labs.validate([True, -1, 1], 3)[1], "item 0 is a bool (True), not 1 or -1")
        self.assertEqual(labs.validate([1, -1.0, 1], 3)[1], "item 1 is a float (-1.0), not 1 or -1")
        self.assertEqual(labs.validate("+0-", 3)[1], "character 1 is '0', not + or -")
        self.assertEqual(labs.validate("+-", 3)[1], "returned a string of 2 characters, not 3")
        self.assertEqual(labs.validate([1, -1], 3)[1], "returned 2 items, not 3")
        self.assertEqual(labs.validate({"x": 1}, 3)[1], "returned a dict of length 1, not a list of 3 integers, "
                                                        "each 1 or -1, or a string of 3 characters, each + or -")

    def test_the_signature_ignores_the_symmetries(self):
        rng = random.Random(7)
        for n in (13, 30, 31):                                      # even and odd lengths
            seq = [rng.choice((1, -1)) for _ in range(n)]
            e = labs.energy(seq)
            want = labs.signature(seq, e)
            images = set()
            for alternate in (False, True):
                s = [v if i % 2 == 0 or not alternate else -v for i, v in enumerate(seq)]
                for negate in (False, True):
                    t = [-v for v in s] if negate else s
                    for reverse in (False, True):
                        image = t[::-1] if reverse else t
                        images.add(labs.text(image))
                        self.assertEqual(labs.energy(image), e)
                        self.assertEqual(labs.canonical(image), labs.canonical(seq))
                        self.assertEqual(labs.signature(image, e), want)
            self.assertEqual(len(images), 8, n)                     # a random sequence has eight distinct images
            self.assertEqual(labs.canonical(seq), min(images))
            self.assertRegex(want, rf"^{e}/[0-9a-f]{{8}}$")
            other = list(seq)
            other[n // 2] = -other[n // 2]
            self.assertNotEqual(labs.canonical(other), labs.canonical(seq))
            self.assertNotEqual(labs.signature(other, e), want)

    def test_the_hex_decoders(self):
        self.assertEqual(labs.text(labs.from_hex_padded("5", 4)), "+-+-")
        self.assertEqual(labs.text(labs.from_hex_padded("58", 5)), "+-+--")       # 0101 1000: three zero bits of padding
        for h, n in (("5", 5), ("580", 5), ("5C", 5)):                             # too short, too long, padding not zero
            with self.assertRaises(ValueError):
                labs.from_hex_padded(h, n)
        # skew, n = 5, d = 3: the hex holds 0 0 1 (one zero bit in front), so half = + + -, then (-1)^1 * half[1], (-1)^2 * half[0]
        self.assertEqual(labs.text(labs.from_hex_skew("1", 5)), "++--+")
        for h, n in (("1", 4), ("", 5), ("01", 5), ("9", 5)):                      # even n, too short, too long, front not zero
            with self.assertRaises(ValueError):
                labs.from_hex_skew(h, n)


class WorldTest(unittest.TestCase):
    def test_every_published_sequence_has_its_recorded_energy(self):
        self.assertEqual(sorted(BEST), [92, 98, 99, 104, 106, 107, 108, 109, 110, 112, 113, 114, 116, 118, 119, 120,
                                        171, 185, 193, 197, 199, 219, 223])
        self.assertEqual(sorted(PUBLISHED), sorted(BEST))
        for n, (kind, h) in PUBLISHED.items():
            seq = {"padded": labs.from_hex_padded, "skew": labs.from_hex_skew}[kind](h, n)
            self.assertEqual(len(seq), n, n)
            self.assertEqual(labs.energy(seq), BEST[n], n)
            self.assertEqual(slow_energy(seq), BEST[n], n)
        self.assertEqual(sorted(n for n, (kind, _) in PUBLISHED.items() if kind == "skew"), [171, 185, 193, 197, 199, 219, 223])

    def test_a_world_for_every_n_of_the_table(self):
        task = Sequences()
        for n, best in BEST.items():
            world = task.build_world(n)
            self.assertEqual(world, task.build_world(n))
            self.assertEqual((world["seed"], world["n"], world["best"], world["sets"]), (n, n, best, {"held": [{"id": "sequence"}]}))
            self.assertEqual(world["start"], labs.energy(labs.start(n)))
            self.assertGreater(world["start"], best)
        for n in (91, 100, 224, 13, 0, "109"):
            with self.assertRaisesRegex(ValueError, "no sequences world"):
                task.build_world(n)

    def test_the_score_scale(self):
        task = Sequences()
        world = task.build_world(109)
        self.assertEqual(task.score(world, world["start"]), 0.0)
        self.assertEqual(task.score(world, world["best"]), 100.0)
        self.assertGreater(task.score(world, world["best"] - 1), 100.0)
        self.assertLess(task.score(world, world["best"] + 1), 100.0)
        self.assertLess(task.score(world, world["start"] + 1000), 0.0)
        self.assertEqual(task.score(world, None), -100.0)
        self.assertEqual(task.rescore(world, "held", [world["best"]], [0]), 100.0)
        f, f_best, f_start = (labs.merit(109, e) for e in (1000, world["best"], world["start"]))
        self.assertEqual(task.score(world, 1000), round(100 * (f - f_start) / (f_best - f_start), 3))

    def test_the_brief_formats(self):
        task = Sequences()
        world = task.build_world(109)
        text = task.brief(world)
        self.assertNotIn("{", text)
        self.assertNotIn("}", text)
        for piece in ("a sequence of 109 values", "from 1 to 108", "C_108^2", "F = 109^2 / (2E)",
                      f"has energy {BEST[109]} (merit factor {labs.merit(109, BEST[109]):.4f})",
                      f"with energy {world['start']} (merit factor {labs.merit(109, world['start']):.4f})",
                      "It gets 20 CPU seconds"):
            self.assertIn(piece, text)
        for n, (kind, h) in PUBLISHED.items():                      # no published sequence leaks into the brief
            world = task.build_world(n)
            seq = {"padded": labs.from_hex_padded, "skew": labs.from_hex_skew}[kind](h, n)
            self.assertNotIn(h, task.brief(world))
            self.assertNotIn(labs.text(seq), task.brief(world))
            self.assertNotIn(h, "".join(task.starting_files(world).values()))


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_program(self, code, task=None, n=109, which="practice"):
        task = task or Sequences()
        world = task.build_world(n)
        folder = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(folder, "construct.py"), "w") as f:
            f.write(code)
        return task.evaluate(world, folder, which), folder, task, world

    def test_the_starting_program_scores_exactly_zero(self):
        task = Sequences()
        world = task.build_world(109)
        got = self.run_program(task.starting_files(world)["construct.py"])[0]
        self.assertEqual(got.score, 0.0)
        self.assertTrue(got.log["valid"])
        self.assertEqual(got.log["e"], world["start"])
        lines = got.feedback.splitlines()
        self.assertEqual(lines[0], f"energy {world['start']}, merit factor {labs.merit(109, world['start']):.4f}")
        f, f_best = labs.merit(109, world["start"]), labs.merit(109, world["best"])
        self.assertEqual(lines[1], f"that is {100 * f / f_best:.2f}% of the best published merit factor, {f_best:.4f} (energy {world['best']})")
        self.assertEqual(lines[3], "problems: none")
        sequence = re.search(r"sequence returned: ([+-]+)", got.feedback).group(1)
        self.assertEqual(sequence, labs.text(labs.start(109)))     # pasting it back reproduces the score exactly

    def test_the_kept_sequence_is_scored_and_the_program_never_run_again(self):
        code = "import random\ndef construct():\n    return [random.choice((1, -1)) for _ in range(109)]\n"
        practice, folder, task, world = self.run_program(code)
        with open(os.path.join(folder, "result.json")) as f:
            kept = json.load(f)
        self.assertEqual(sorted(kept), ["e", "problem", "sequence", "valid"])
        self.assertRegex(kept["sequence"], r"^[+-]{109}$")         # kept as text, whichever form was returned
        for which in ("held", "verify", "held"):
            again = task.evaluate(world, folder, which)
            self.assertEqual((again.score, again.values, again.log["signature"]), (practice.score, practice.values, practice.log["signature"]))
            self.assertIsNone(again.log["cpu"])               # not run: no CPU was used
        self.assertEqual(kept["e"], practice.log["e"])
        self.assertEqual(practice.values, [labs.energy(signs(kept["sequence"]))])

    def test_a_returned_string_is_scored_like_the_list(self):
        task = Sequences()
        world = task.build_world(109)
        text = labs.text(labs.start(109))
        got = self.run_program(f"def construct():\n    return {text!r}\n")[0]
        self.assertEqual((got.score, got.log["e"]), (0.0, world["start"]))

    def test_a_program_that_never_stops_is_cut_off(self):
        got = self.run_program("def construct():\n    while True:\n        pass\n", task=QuickSequences())[0]
        self.assertEqual(got.score, -100.0)
        self.assertIn("ran out of time", got.feedback)

    def test_a_run_given_up_on_the_clock_is_the_labs_failure(self):
        with self.assertRaisesRegex(sandbox.SandboxError, "given up after 4 seconds"):
            self.run_program("import time\ndef construct():\n    time.sleep(60)\n", task=QuickSequences(), n=109)

    def test_a_failed_run_scores_minus_100_and_says_why(self):
        cases = {"raise ValueError('no luck here')": "raised ValueError: no luck here",
                 "return {1, -1}": "construct() returned a set, which is not a list of 109 integers",
                 "return [1] * 108": "returned 108 items, not 109",
                 "return [1.0] * 109": "item 0 is a float (1.0), not 1 or -1",
                 "return '+' * 108 + '0'": "character 108 is '0', not + or -",
                 "import os; os._exit(3)": "stopped (exit 3)"}
        for body, why in cases.items():
            got = self.run_program(f"def construct():\n    {body}\n")[0]
            self.assertEqual(got.score, -100.0, body)
            self.assertFalse(got.log["valid"], body)
            self.assertIn(why, got.feedback, body)
            self.assertIn("no sequence to measure: the run failed, so it scores -100", got.feedback, body)

    def test_printing_is_capped(self):
        got = self.run_program("def construct():\n    print('x' * 5000)\n    return [1, -1] * 54 + [1]\n")[0]
        printed = got.feedback.split("what your program printed (first 1500 characters):\n")[1]
        self.assertEqual(printed, "x" * 1500)

    def test_a_scripted_colony(self):
        task = Sequences()
        world = task.build_world(109)
        folder = os.path.join(self.tmp, "colony")
        run_colony(task, ORGANIZATIONS["open_board"](), "seed109", world, agents.ScriptedAgent(task.fake_agent), folder,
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
