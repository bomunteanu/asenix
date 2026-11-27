import functools
import os
import random
import shutil
import tempfile
import unittest
from collections import Counter
from dataclasses import replace

from orgbench import agents, sandbox
from orgbench.organization import Budget
from orgbench.organizations import ORGANIZATIONS
from orgbench.record import read
from orgbench.runner import run_colony
from orgbench.tasks.predict import Predict, gifted
from orgbench.tasks.predict import text
from orgbench.tests.test_workshop import docker_ready

WORDS = ("the of and to in is that it was for on are as with his they at be this from have or by one had not but what all "
         "were when we there can an your which their said if do will each about how up out them then she many some so").split()


class QuickPredict(Predict):
    """The same task with a 3-second CPU limit and a short wall time, so that a program that never stops is cut off quickly."""
    limits = replace(Predict.limits, cpu_seconds=3.0)

    def wall_seconds(self):
        return 8


def synthetic(seed=7, size=60 * 200 + 50):
    """English-like text: a seeded walk over a few dozen words in which each word is followed by one of four others."""
    rng, out, i, n = random.Random(seed), [], 0, 0
    while n < size:
        i = (i * 7 + rng.choice((1, 2, 3, 5))) % len(WORDS)
        word = WORDS[i] + (".\n" if rng.random() < 0.1 else " ")
        out.append(word)
        n += len(word)
    return "".join(out)[:size]


@functools.cache
def world():
    return QuickPredict().world_from_text(synthetic(), 5, block=200, n=4)


def count(s, g):
    """How often g occurs in s, overlapping occurrences included."""
    return sum(s.startswith(g, i) for i in range(len(s)))


BETTER = '''
from collections import Counter


def predictor(train, alphabet):
    """Witten-Bell blend of orders 0 to 4, which also learns from every character it is told."""
    counts = Counter()
    for k in range(1, 6):
        counts.update(train[i:i + k] for i in range(len(train) - k + 1))
    seen = []

    def step(c):
        if c is None:
            seen.clear()
        else:
            seen.append(c)
            for k in range(1, min(5, len(seen)) + 1):
                counts["".join(seen[-k:])] += 1
        p = [1.0 / len(alphabet)] * len(alphabet)
        for k in range(min(4, len(seen)) + 1):
            context = "".join(seen[len(seen) - k:])
            nexts = [counts[context + a] for a in alphabet]
            n, u = sum(nexts), sum(map(bool, nexts))
            if n == 0:
                break
            p = [(x + u * q) / (n + u) for x, q in zip(nexts, p)]
        return p
    return step
'''

PEEK = '''
import json, os, sys


def predictor(train, alphabet):
    with open(sys.argv[-1]) as f:
        given = json.load(f)
    try:
        open(f"/proc/{os.getppid()}/mem", "rb").close()
        parent = "readable"
    except OSError as e:
        parent = type(e).__name__
    print("file", sorted(given), given == {"train": train, "alphabet": alphabet}, "tmp", len(os.listdir("/tmp")), "parent", parent)

    def step(c):
        print("|" if c is None else c, end="")
        return [1] * len(alphabet)
    return step
'''


class TextTest(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(text.clean("a\tb\r\ncé\x00~ }\n"), "a    b\nc??~ }\n")
        self.assertEqual(text.clean(""), "")

    def test_split(self):
        t = synthetic()
        pieces = [t[i:i + 200] for i in range(0, 60 * 200, 200)]
        self.assertEqual(len(set(pieces)), 60)                       # every piece can be told apart by its text
        train, practice, held = text.split(t, 5, block=200, n=4)
        self.assertEqual((len(practice), len(held), len(train)), (4, 4, 52 * 200))
        self.assertTrue(all(len(s) == 200 for s in practice + held))
        p, h = [pieces.index(s) for s in practice], [pieces.index(s) for s in held]
        self.assertEqual((p, h), (sorted(p), sorted(h)))             # each set in text order
        self.assertFalse(set(p) & set(h))
        self.assertEqual(train, "".join(s for i, s in enumerate(pieces) if i not in set(p + h)))
        self.assertEqual(text.split(t, 5, block=200, n=4), (train, practice, held))
        self.assertNotEqual(text.split(t, 6, block=200, n=4)[1], practice)
        self.assertEqual(len(text.split(t[:12 * 200], 5, block=200, n=4)[0]), 4 * 200)
        with self.assertRaisesRegex(ValueError, "11 pieces of 200 characters, fewer than 12"):
            text.split(t[:12 * 200 - 1], 5, block=200, n=4)

    def test_probability(self):
        w = [3, 0, 1.5, 7]
        self.assertAlmostEqual(sum(text.probability(w, i) for i in range(4)), 1.0, places=12)
        self.assertEqual(text.probability(w, 1), text.FLOOR / 4)
        self.assertAlmostEqual(text.probability([5, 0], 0), (1 - text.FLOOR) + text.FLOOR / 2, places=15)

    def test_the_starting_predictor(self):
        train, alphabet = "abcabdabcca", ["a", "b", "c", "d", "x"]
        N, A = len(train), len(alphabet)
        p0 = [(count(train, c) + 1) / (N + A) for c in alphabet]

        def p1(a):
            return [(count(train, a + c) + 2 * p0[i]) / (count(train[:-1], a) + 2) for i, c in enumerate(alphabet)]

        def p2(a, b):
            return [(count(train, a + b + c) + 2 * q) / (count(train[:-1], a + b) + 2) for c, q in zip(alphabet, p1(b))]
        step = text.starting(train, alphabet)
        for got, want in ((step(None), p0), (step("a"), p1("a")), (step("b"), p2("a", "b")), (step("c"), p2("b", "c")),
                          (step(None), p0), (step("c"), p1("c")), (step("x"), p2("c", "x"))):
            self.assertEqual(len(got), A)
            self.assertTrue(all(v > 0 for v in got))
            self.assertAlmostEqual(sum(got), 1.0, places=12)
            for g, x in zip(got, want):
                self.assertAlmostEqual(g, x, places=14)

    def test_the_reference(self):
        w = world()
        for which in ("practice", "held"):
            ref = text.reference(w["train"], [s["text"] for s in w["sets"][which]])
            self.assertTrue(0 < ref < 8, ref)


class WorldTest(unittest.TestCase):
    def test_the_world(self):
        w, t = world(), synthetic()
        train, practice, held = text.split(t, 5, block=200, n=4)
        self.assertEqual(list(w), ["seed", "block", "alphabet", "train", "sample", "sets", "start", "ref"])
        self.assertEqual((w["seed"], w["block"], w["alphabet"], w["train"], w["sample"]), (5, 200, sorted(set(t)), train, 20000))
        self.assertEqual(w["sets"], {"practice": [{"id": i, "text": s} for i, s in enumerate(practice)],
                                     "held": [{"id": i, "text": s} for i, s in enumerate(held)]})
        for which, stretches in (("practice", practice), ("held", held)):
            per = text.bits(text.starting, train, w["alphabet"], stretches)
            self.assertEqual(w["start"][which], sum(per) / len(per))
            self.assertEqual(w["ref"][which], text.reference(train, stretches))
            self.assertLess(w["ref"][which], w["start"][which])

    def test_a_missing_source_file_is_named(self):
        class Elsewhere(Predict):
            SOURCE = ["/nowhere/perlfunc.pod"]
        with self.assertRaisesRegex(ValueError, "Perl manual pages that ship with macOS.*/nowhere/perlfunc.pod"):
            Elsewhere().build_world(1)

    @unittest.skipUnless(all(os.path.exists(p) for p in Predict.SOURCE), "the Perl manual pages are not on this machine")
    def test_the_real_world(self):
        w = Predict().build_world(1)
        self.assertEqual((len(w["train"]), len(w["alphabet"])), (778000, 96))
        for which in ("practice", "held"):
            self.assertEqual([len(s["text"]) for s in w["sets"][which]], [2000] * 10)
            self.assertLess(w["ref"][which], w["start"][which])

    def test_the_score_scale(self):
        task, w = Predict(), world()
        for which in ("practice", "held"):                           # one fixed scale, the same for both sets
            self.assertEqual(task.score(w, which, 3.0), 0.0)
            self.assertEqual(task.score(w, which, 1.8), 100.0)
            self.assertEqual(task.score(w, which, 1.68), 110.0)
            self.assertEqual(task.score(w, which, 2.4), 50.0)
            self.assertEqual(task.score(w, which, 2.1234), round(100 * (3.0 - 2.1234) / 1.2, 3))
            self.assertEqual(task.score(w, which, 103.0), -100.0)
            self.assertEqual(task.score(w, which, None), -100.0)
        values = [1.0, 2.0, None, 4.0]
        self.assertEqual(task.rescore(w, "held", values, [0, 0, 1]), task.score(w, "held", 4 / 3))
        self.assertEqual(task.rescore(w, "held", values, [3]), task.score(w, "held", 4.0))
        self.assertEqual(task.rescore(w, "held", values, [0, 2]), -100.0)

    def test_the_brief_formats(self):
        task, w = Predict(), world()
        code = "def predictor(train, alphabet):\n    return lambda c: [1] * len(alphabet)\n"
        for world_, sentence in ((w, "`model.py` in this folder is what the owner has now: it predicts each character from the two before it."),
                                 (gifted(w, code, 12.5), "`model.py` in this folder is the best predictor other researchers have "
                                                         "reached so far (practice score 12.5); it is yours to improve.")):
            brief = task.brief(world_)
            self.assertNotIn("{", brief)
            self.assertNotIn("}", brief)
            for piece in (sentence, "stretches of 200 characters", "the training text (10400 characters)",
                          f"the list of the {len(w['alphabet'])} characters", "all the predictions for 800 test characters",
                          "gets 20 CPU seconds", "holds the first 10400 characters of the training text",
                          "0 is 3.0 bits per character and 100 is 1.8", "(so 1.68 bits per character scores 110)",
                          f"the owner's simple predictor costs {w['start']['practice']:.3f} bits per character",
                          f"given the same training text costs {w['ref']['practice']:.3f}.",
                          "on 4 practice stretches", "on 4 other stretches"):
                self.assertIn(piece, brief)

    def test_the_starting_files(self):
        task, w = Predict(), world()
        with open(os.path.join(os.path.dirname(text.__file__), "starting_model.py")) as f:
            start = f.read()
        self.assertEqual(task.starting_files(w), {"model.py": start, "sample.txt": w["train"][:20000]})
        code = "def predictor(train, alphabet):\n    return lambda c: [1] * len(alphabet)\n"
        g = gifted(w, code, 12.5)
        self.assertEqual(task.starting_files(g), {"model.py": code, "sample.txt": w["train"][:20000]})
        self.assertEqual(g, dict(w, start_program=code, start_score=12.5))
        self.assertNotIn("start_program", w)                         # the world itself is not changed


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_program(self, code, which="practice"):
        folder = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(folder, "model.py"), "w") as f:
            f.write(code)
        return QuickPredict().evaluate(world(), folder, which)

    def printed(self, got):
        return got.feedback.split("what your program printed (first 1500 characters):\n")[1]

    def test_the_starting_program_costs_exactly_what_the_world_records(self):
        w = world()
        code = Predict().starting_files(w)["model.py"]
        got = {}
        for which in ("practice", "held"):
            got[which] = self.run_program(code, which)
            stretches = [s["text"] for s in w["sets"][which]]
            self.assertEqual(got[which].values, text.bits(text.starting, w["train"], w["alphabet"], stretches))
            self.assertEqual((got[which].score, got[which].log["bits"], got[which].log["valid"], got[which].log["problem"]),
                             (Predict().score(w, which, w["start"][which]), w["start"][which], True, None))
            self.assertIsInstance(got[which].log["cpu"], float)
        self.assertEqual(got["held"].feedback, "")                   # nothing about the held set is shown
        lines = got["practice"].feedback.splitlines()
        self.assertEqual(lines[0], f"bits per character {w['start']['practice']:.4f} (the owner's simple predictor: "
                                   f"{w['start']['practice']:.4f}; the compression program: {w['ref']['practice']:.4f})")
        self.assertRegex(lines[1], r"^by stretch: \d\.\d{3} \d\.\d{3} \d\.\d{3} \d\.\d{3}$")
        self.assertEqual(lines[2:], ["problems: none"])

    def test_a_better_program_scores_above_the_starting_one(self):
        w = world()
        for which in ("practice", "held"):
            got = self.run_program(BETTER, which)
            self.assertGreater(got.score, Predict().score(w, which, w["start"][which]), which)
            self.assertLess(got.log["bits"], w["start"][which])

    def test_an_invalid_answer_scores_minus_100_and_says_why(self):
        A = len(world()["alphabet"])
        cases = {"return lambda c: [1.0] * (len(alphabet) - 1)": f"step returned {A - 1} weights, not {A}",
                 "w = [1.0] * len(alphabet); w[7] = -0.5; return lambda c: w": "weight 7 is negative (-0.5)",
                 "w = [1] * len(alphabet); w[3] = 'x'; return lambda c: w": "weight 3 is not a number (a str)",
                 "w = [1] * len(alphabet); w[1] = True; return lambda c: w": "weight 1 is not a number (a bool)",
                 "w = [1] * len(alphabet); w[0] = float('nan'); return lambda c: w": "weight 0 is not finite (nan)",
                 "w = [1] * len(alphabet); w[2] = float('inf'); return lambda c: w": "weight 2 is not finite (inf)",
                 "return lambda c: [0] * len(alphabet)": "every weight is zero",
                 "return lambda c: {'a': 1}": f"step returned a dict, not a list of {A} numbers",
                 "return 'abc'": "predictor returned a str, not a function",
                 "told = []\n    def step(c):\n        told.append(c)\n        return [1] * (len(alphabet) + (len(told) > 10))\n"
                 "    return step": f"step returned {A + 1} weights, not {A}"}          # every answer is checked, not only the first
        for body, why in cases.items():
            got = self.run_program(f"def predictor(train, alphabet):\n    {body}\n")
            self.assertEqual((got.score, got.values, got.log["valid"]), (-100.0, [None] * 4, False), body)
            self.assertEqual(got.log["problem"], why, body)
            self.assertEqual(got.feedback.splitlines()[:2], ["no result: the run failed, so it scores -100", "problems: " + why], body)
        got = self.run_program("def predictor(train, alphabet):\n    return lambda c: tuple([1] * len(alphabet))\n")
        self.assertEqual(got.log["problem"], None)                    # a tuple of ints will do

    def test_weights_that_get_past_the_childs_check_are_refused(self):
        for bad in ("float('nan')", "-1.0"):                          # the parent checks again, and never crashes
            got = self.run_program("import sys\ndef predictor(train, alphabet):\n"
                                   "    sys.modules['__main__'].problem = lambda ws, n: None\n"
                                   f"    return lambda c: [{bad}] + [1.0] * (len(alphabet) - 1)\n")
            self.assertEqual((got.score, got.log["problem"]), (-100.0, "the program tampered with the lab's messages or checks"), bad)

    def test_a_program_that_raises_or_stops(self):
        cases = {"raise ValueError('no luck here')": "the program raised ValueError: no luck here",
                 "return lambda c: {}['x']": "the program raised KeyError: 'x'",
                 "import os\n    return lambda c: os._exit(3)": "the program stopped (exit 3) before it finished"}
        for body, why in cases.items():
            got = self.run_program(f"def predictor(train, alphabet):\n    {body}\n")
            self.assertEqual((got.score, got.log["problem"]), (-100.0, why), body)
            self.assertIn("no result: the run failed, so it scores -100\nproblems: " + why, got.feedback)

    def test_a_program_that_never_stops_is_cut_off(self):
        got = self.run_program("def predictor(train, alphabet):\n    while True:\n        pass\n")
        self.assertEqual((got.score, got.log["problem"]), (-100.0, "the program ran out of time (3 CPU seconds)"))

    def test_a_run_given_up_on_the_clock_is_the_labs_failure(self):
        with self.assertRaisesRegex(sandbox.SandboxError, "given up after 8 seconds"):
            self.run_program("import time\ndef predictor(train, alphabet):\n    time.sleep(60)\n")

    def test_printing_is_capped(self):
        got = self.run_program("def predictor(train, alphabet):\n    print('x' * 5000)\n    return lambda c: [1] * len(alphabet)\n")
        self.assertEqual(got.log["problem"], None)
        self.assertEqual(self.printed(got), "x" * 1500)

    def test_a_program_cannot_see_ahead(self):
        w = world()
        got = self.run_program(PEEK)
        first, told = self.printed(got).split("\n", 1)
        # the file it reads holds the training text and the alphabet and nothing else, it is the only file in /tmp,
        # and the parent's memory (which holds the test text) cannot be read
        self.assertEqual(first, "file ['alphabet', 'train'] True tmp 1 parent PermissionError")
        # step was called with exactly the characters that had come, in order, and never a stretch's last one
        self.assertEqual(told, "|" + "|".join(s["text"][:-1] for s in w["sets"]["practice"]).rstrip())

    def test_scripted_colonies(self):
        task, w = QuickPredict(), world()
        for org in ("independent", "open_board"):
            folder = os.path.join(self.tmp, org)
            run_colony(task, ORGANIZATIONS[org](), "synthetic", w, agents.ScriptedAgent(task.fake_agent), folder,
                       os.path.join(self.tmp, "work", org), budget=Budget(sessions=8), log=lambda line: None)
            events = read(os.path.join(folder, "record.jsonl"))
            kinds = Counter(e["kind"] for e in events)
            subs = [e for e in events if e["kind"] == "submission"]
            self.assertEqual((kinds["session_end"], kinds["handover"], len(subs), kinds["colony_end"]), (8, 8, 16, 1), org)
            self.assertGreater(kinds["fetch"], 0, org)
            given = QuickPredict().score(w, "practice", w["start"]["practice"])
            self.assertIn(given, [s["practice"] for s in subs])     # model.py as given costs exactly what the world records
            self.assertTrue(any(s["note"].startswith("both smoothing constants set to") for s in subs), org)
            self.assertTrue(all(s["practice"] > -100 and s["secret"]["held"] > -100 for s in subs), org)
