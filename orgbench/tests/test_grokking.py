import inspect
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from unittest import mock

from orgbench import agents
from orgbench.cli import main
from orgbench.lab_server import Lab
from orgbench.organization import AgentSpec
from orgbench.organizations import ORGANIZATIONS
from orgbench.record import Record, read
from orgbench.runner import LAB_TOOL, run_colony
from orgbench.sandbox import SandboxError
from orgbench.task import Limits
from orgbench.tasks.grokking import Grokking, lanes, measure, space, trainer
from orgbench.tasks.grokking.task import CAP, DEFAULTS, EXAMPLES, FAKE, HELD, TRUTH_RUNS, describe, truth
from orgbench.tasks.machine.base import MIN_SCORED
from orgbench.tests.stub import StubTask
from orgbench.tests.test_workshop import docker_ready

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run(**result):
    """One training run's result."""
    return dict({"grokked": None, "memorised": 400, "unseen": 0.5, "steps": CAP, "diverged": False, "seconds": 1.0,
                 "device": "cpu"}, **result)


def canned(**result):
    """A training run that always gives this result."""
    return lambda setting, seed, cap: run(**result)


def torch_missing():
    return subprocess.run([sys.executable, "-c", "import torch"], capture_output=True).returncode != 0


def measurements(grokked, not_grokked, seed=3):
    """data.json entries of fake runs at random settings: so many that grokked and so many that did not."""
    rng, want, data = random.Random(seed), {True: grokked, False: not_grokked}, []
    while want[True] or want[False]:
        s = space.draw(rng)
        r = measure.fake(s, rng.randrange(1000), CAP)
        if want[r["grokked"] is not None]:
            want[r["grokked"] is not None] -= 1
            data.append({"settings": s, "steps": r["grokked"] or CAP, "grokked": r["grokked"] is not None,
                         "memorised": r["memorised"], "unseen": r["unseen"], "by": "a0"})
    return [dict(m, n=i + 1) for i, m in enumerate(data)]


# A program that knows the fake's rule: the chance that its noise keeps a run within the cap, and the steps without noise.
KNOWS_THE_FAKE = ("import math\n" + f"BASE = {measure.BASE!r}\nOPERATIONS = {measure.OPERATIONS!r}\n"
                  f"NOISE = {measure.NOISE!r}\nCAP = {CAP}\n\n" + inspect.getsource(measure.fake_log2_steps)
                  + "\n\ndef predict(settings):\n    x = fake_log2_steps(settings)\n"
                  "    return [0.5 * (1 + math.erf((math.log2(CAP) - x) / (NOISE * 2 ** 0.5))), 2 ** x]\n")


class SpaceTest(unittest.TestCase):
    def test_a_drawn_setting_lies_within_bounds(self):
        rng = random.Random(1)
        for _ in range(300):
            s = space.draw(rng)
            self.assertEqual(list(s), list(space.NAMES))
            for name, v in s.items():
                if name in space.CHOICES:
                    self.assertIn(v, space.CHOICES[name])
                else:
                    self.assertTrue(space.RANGES[name][0] <= v <= space.RANGES[name][1], (name, v))
            self.assertEqual(space.check(s), s)

    def test_check_accepts_text_and_refuses_mistakes(self):
        words = {n: str(v) for n, v in DEFAULTS.items()}
        self.assertEqual(space.check(words), DEFAULTS)
        self.assertEqual(space.check(dict(words, batch_size="256"))["batch_size"], 256)
        self.assertEqual(space.check(dict(words, batch_size="256.0"))["batch_size"], 256)      # a whole number, however written
        name, (low, high, _) = next(iter(space.RANGES.items()))
        bad = [{"colour": "red"}, {name: str(high * 2)}, {name: str(low / 2)}, {name: "nan"}, {name: "fast"},
               {"operation": "power"}, {"batch_size": "100"}, {"batch_size": "big"}, {"batch_size": "inf"},
               {"batch_size": "256.5"}]
        for change in bad:
            with self.assertRaises(ValueError, msg=change):
                space.check(dict(words, **change))
        with self.assertRaisesRegex(ValueError, "missing"):
            space.check({n: v for n, v in words.items() if n != name})


class LanesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.folder = self.dir.name

    def tearDown(self):
        self.dir.cleanup()

    def lanes_set(self, text):
        return mock.patch.dict(os.environ, {"ORGBENCH_LANES": text})

    def test_the_environment_says_how_many_lanes(self):
        with self.lanes_set("2 3"):
            self.assertEqual(lanes.names(), ["mps0", "mps1", "mps2", "cpu0", "cpu1"])
        with mock.patch.dict(os.environ):
            os.environ.pop("ORGBENCH_LANES", None)
            self.assertEqual(lanes.names(), [f"cpu{i}" for i in range(10)])
        for wrong in ("ten", "1", "0 0", "-1 2"):
            with self.lanes_set(wrong), self.assertRaises(ValueError, msg=wrong):
                lanes.names()

    def test_two_holders_never_share_a_lane(self):
        inside, most, guard = [0], [0], threading.Lock()

        def hold():
            with lanes.lane(self.folder):
                with guard:
                    inside[0] += 1
                    most[0] = max(most[0], inside[0])
                time.sleep(0.1)
                with guard:
                    inside[0] -= 1
        with self.lanes_set("3 0"):
            threads = [threading.Thread(target=hold) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(most[0], 3)
        with self.lanes_set("1 1"), lanes.lane(self.folder) as first, lanes.lane(self.folder) as second:
            self.assertEqual((first, second), ("mps", "cpu"))          # the GPU lane is tried first

    def test_a_lane_is_free_again_when_its_holder_leaves(self):
        with self.lanes_set("1 0"):
            with lanes.lane(self.folder):
                pass
            t0 = time.time()
            with lanes.lane(self.folder) as device:
                self.assertEqual(device, "cpu")
            self.assertLess(time.time() - t0, lanes.POLL)

    def waiter(self, got):
        """A thread that takes a lane and records its device."""
        def take():
            with lanes.lane(self.folder) as device:
                got.append(device)
        t = threading.Thread(target=take)
        t.start()
        return t

    def test_with_every_lane_taken_a_caller_waits_for_one(self):
        release = threading.Event()

        def hold():
            with lanes.lane(self.folder):
                release.wait(10)
        with self.lanes_set("2 0"):
            holders = [threading.Thread(target=hold) for _ in range(2)]
            for t in holders:
                t.start()
            time.sleep(0.3)
            got = []
            third = self.waiter(got)
            time.sleep(0.6)
            self.assertEqual(got, [])
            release.set()
            third.join(5)
            self.assertEqual(got, ["cpu"])
            for t in holders:
                t.join()

    def test_a_lane_frees_itself_when_its_holder_is_killed(self):
        child = ("import sys, time\nfrom orgbench.tasks.grokking import lanes\nwith lanes.lane(sys.argv[1]):\n"
                 "    print('held', flush=True)\n    time.sleep(60)\n")
        with self.lanes_set("1 0"):
            p = subprocess.Popen([sys.executable, "-c", child, self.folder], cwd=ROOT, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(p.stdout.readline().strip(), "held")
                got = []
                waiting = self.waiter(got)
                time.sleep(0.6)
                self.assertEqual(got, [])
            finally:
                p.kill()
                p.wait()
                p.stdout.close()
            waiting.join(5)
            self.assertEqual(got, ["cpu"])


class MeasureTest(unittest.TestCase):
    def test_the_fake_has_the_shape_of_a_real_run(self):
        rng = random.Random(2)
        results = [(s, measure.fake(s, seed, CAP)) for s in (space.draw(rng) for _ in range(300)) for seed in (1, 2)]
        for s, r in results:
            self.assertEqual(set(r), {"grokked", "memorised", "unseen", "steps", "diverged", "seconds", "device"})
            self.assertEqual(r["steps"], r["grokked"] or CAP)
            for step in (r["grokked"], r["memorised"]):
                self.assertTrue(step is None or (step % trainer.CHECK == 0 and step <= CAP), r)
            self.assertTrue(0 <= r["unseen"] <= 1)
        self.assertGreater(sum(r["grokked"] is None for _, r in results), 0)          # some settings never grok
        self.assertGreater(sum(r["grokked"] is not None for _, r in results), len(results) // 2)
        s = dict(DEFAULTS)
        self.assertEqual(measure.fake(s, 7, CAP), measure.fake(s, 7, CAP))          # a function of setting and seed
        self.assertNotEqual(len({measure.fake(s, seed, CAP)["grokked"] for seed in range(20)}), 1)   # the seed adds noise

        def steps(**change):
            return sum(measure.fake(dict(s, **change), seed, CAP)["steps"] for seed in range(20))
        self.assertGreater(steps(learning_rate=0.002), steps(learning_rate=0.01))
        self.assertGreater(steps(weight_decay=0.5), steps(weight_decay=2.0))

    def trainer_answering(self, code):
        """Point measure.run at a stand-in trainer made of this code."""
        path = os.path.join(self.dir.name, "trainer.py")
        with open(path, "w") as f:
            f.write(code)
        return mock.patch.object(measure, "TRAINER", path)

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.lanes = mock.patch.object(lanes, "FOLDER", os.path.join(self.dir.name, "lanes"))
        self.lanes.start()

    def tearDown(self):
        self.lanes.stop()
        self.dir.cleanup()

    def test_a_failing_training_run_is_the_labs_failure(self):
        cases = {"exit": ("import sys\nsys.exit('broken')\n", "failed"),
                 "garbage": ("print('hello')\n", "unexpected form"),
                 "wrong dict": ("print('{\"grokked\": \"soon\"}')\n", "unexpected form"),
                 "slow": ("import time\ntime.sleep(30)\n", "did not finish")}
        for name, (code, message) in cases.items():
            with self.trainer_answering(code), mock.patch.object(measure, "GRACE", 1.0), \
                    mock.patch.dict(os.environ, {"ORGBENCH_LANES": "1 0"}):
                with self.assertRaisesRegex(SandboxError, message, msg=name):
                    measure.run(DEFAULTS, 1, 0)

    @unittest.skipIf(torch_missing(), "PyTorch cannot be imported by this Python, so no real training run is tried")
    def test_a_real_training_run_is_the_same_twice_on_the_cpu(self):
        with mock.patch.dict(os.environ, {"ORGBENCH_LANES": "1 0"}):
            a, b = (measure.run(DEFAULTS, 3, 100) for _ in range(2))
        self.assertEqual(set(a), {"grokked", "memorised", "unseen", "steps", "diverged", "seconds", "device"})
        self.assertEqual((a["device"], a["steps"] <= 100, a["diverged"]), ("cpu", True, False))
        self.assertEqual({k: v for k, v in a.items() if k != "seconds"}, {k: v for k, v in b.items() if k != "seconds"})


class WorldTest(unittest.TestCase):
    def test_a_world_holds_the_truth_of_its_drawn_settings(self):
        task = Grokking(train=measure.fake)
        world = task.build_world(3)
        cases = world["sets"]["held"]
        self.assertEqual((len(cases), list(world["sets"]), world["cap"], world["fake"]), (HELD, ["held"], CAP, True))
        self.assertEqual(world["knobs"], list(space.NAMES))
        for c in cases:
            self.assertEqual(len(c["runs"]), TRUTH_RUNS)
            self.assertEqual(c["truth"], truth(c["runs"]))
        timed = [c["truth"][1] for c in cases if c["truth"][1] is not None]
        self.assertEqual(world["start"], [round(sum(c["truth"][0] for c in cases) / HELD, 3), round(sum(timed) / len(timed), 3)])
        self.assertEqual(json.dumps(world), json.dumps(task.build_world(3)))
        other = Grokking(train=canned(grokked=100, steps=100)).build_world(3)       # other runs, same settings
        self.assertEqual([c["settings"] for c in other["sets"]["held"]], [c["settings"] for c in cases])
        self.assertNotEqual(task.build_world(4)["sets"]["held"][0]["settings"], cases[0]["settings"])
        seeds = {s for c in Grokking(train=lambda st, seed, cap: dict(measure.fake(st, seed, cap), seed=seed))
                 .build_world(3)["sets"]["held"] for s in [r["seed"] for r in c["runs"]]}
        self.assertEqual(len(seeds), HELD * TRUTH_RUNS)                              # every run its own seed

    def test_the_truth_of_a_setting_is_whether_and_when_its_runs_grokked(self):
        self.assertEqual(truth([run(grokked=1024, steps=1024), run(grokked=256, steps=256)]), [1.0, 9.0])
        self.assertEqual(truth([run(), run(grokked=512, steps=512)]), [0.5, 9.0])
        self.assertEqual(truth([run(), run(grokked=800, steps=800, diverged=True)]), [0.0, None])     # diverged: did not grok
        world = Grokking(train=lambda s, seed, cap: run(grokked=None if seed % 3 == 0 else 50 * (1 + seed % 40),
                                                        steps=CAP if seed % 3 == 0 else 50 * (1 + seed % 40))).build_world(2)
        shares = Counter(c["truth"][0] for c in world["sets"]["held"])
        self.assertEqual(sorted(shares), [0.0, 0.5, 1.0])
        self.assertTrue(all((c["truth"][1] is None) == (c["truth"][0] == 0.0) for c in world["sets"]["held"]))
        with self.assertRaisesRegex(ValueError, "no run of world 2 grokked"):
            Grokking(train=canned(grokked=None, steps=CAP)).build_world(2)

    def test_an_answer_is_two_numbers_put_within_bounds(self):
        task, world = Grokking(train=measure.fake), {"cap": CAP, "start": [0.6, 10.0]}
        raw = [[0.8, 1500], [1.7, 10], [-0.2, 10 ** 9], [0.5], 0.5, [True, 100], [float("nan"), 100], None, "fast",
               [0.5, 100, 3]]
        values, invalid = task._clean(world, raw, len(raw) + 1)                     # the last one is missing
        self.assertEqual(values[:3], [[0.8, math.log2(1500)], [1.0, math.log2(trainer.CHECK)], [0.0, math.log2(CAP)]])
        self.assertEqual(values[3:], [[0.6, 10.0]] * 8)
        self.assertEqual(invalid, 8)

    def test_when_counts_only_settings_where_a_run_grokked(self):
        task = Grokking(train=measure.fake)
        world = task.build_world(1)
        cases = world["sets"]["held"]
        never = [i for i, c in enumerate(cases) if c["truth"][1] is None]
        timed = [i for i, c in enumerate(cases) if c["truth"][1] is not None]
        self.assertTrue(never and timed)
        exact = [[c["truth"][0], c["truth"][1] if c["truth"][1] is not None else 99.0] for c in cases]
        self.assertEqual(task.gauge_scores(world, "held", exact, range(HELD)), [100.0, 100.0])
        self.assertEqual(task.rescore(world, "held", exact, timed[:5] + never[:5]), 100.0)
        self.assertEqual(task.gauge_scores(world, "held", exact, never[:5] + timed[:1])[1], -100.0)   # one case: no variance
        self.assertEqual(task.gauge_scores(world, "held", exact, never[:5])[1], -100.0)               # none at all

    def test_a_build_resumes_from_its_cache(self):
        calls, failed, lock = Counter(), [], threading.Lock()

        def counted(setting, seed, cap):
            with lock:
                calls["runs"] += 1
                if calls["runs"] == 50 and not failed:
                    failed.append(True)
                    raise SandboxError("interrupted")
            return measure.fake(setting, seed, cap)
        with tempfile.TemporaryDirectory() as cache:
            task, lines = Grokking(train=counted), []
            with self.assertRaises(SandboxError):
                task.build_world(5, cache=cache)
            kept = len(os.listdir(cache))
            self.assertTrue(0 < kept < HELD * TRUTH_RUNS)
            calls.clear()
            world = task.build_world(5, cache=cache, log=lines.append)
            self.assertEqual(calls["runs"], HELD * TRUTH_RUNS - kept)
            self.assertEqual(json.dumps(world), json.dumps(Grokking(train=measure.fake).build_world(5)))
            self.assertEqual(lines[0], f"20 of {HELD * TRUTH_RUNS} training runs done")
            self.assertEqual(len(lines), HELD * TRUTH_RUNS // 20)
            calls.clear()
            task.build_world(5, cache=cache)
            self.assertEqual(calls["runs"], 0)
            path = os.path.join(cache, "0-0.json")
            with open(path) as f:
                kept = json.load(f)
            with open(path, "w") as f:
                json.dump(dict(kept, job=dict(kept["job"], cap=CAP + 1)), f)          # kept under another cap
            task.build_world(5, cache=cache)
            self.assertEqual(calls["runs"], 1)

    def test_the_fake_is_used_only_when_asked_for(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(FAKE, None)
            self.assertEqual((Grokking().train, Grokking().fake), (measure.run, False))
            os.environ[FAKE] = "1"
            self.assertEqual((Grokking().train, Grokking().fake), (measure.fake, True))
            os.environ[FAKE] = "yes"
            with self.assertRaises(ValueError):
                Grokking()
        self.assertTrue(Grokking(train=canned(grokked=100, steps=100)).fake)           # anything but the real run is fake

    def test_the_brief_is_written_from_the_constants(self):
        task = Grokking(train=measure.fake)
        world = task.build_world(1)
        text = task.brief(world)
        self.assertTrue(text.startswith("You are a researcher working out when a small neural network groks"))
        self.assertTrue(text.rstrip().endswith("so you know what caused a change."))
        for fact in (f"cap of {CAP} steps", f"judged on {HELD} settings", f"trained {TRUTH_RUNS} times",
                     f"needs at least {MIN_SCORED} runs that grokked", f"up to {task.experiments_at_once} at a time",
                     "return [0.8, 1500]", "- whether: ", "- when: ",
                     f"{round(task.limits.cpu_seconds)} CPU seconds", space.line(DEFAULTS)):
            self.assertIn(fact, text)
        for name in space.NAMES:
            self.assertIn(f"  - {name}: ", text)
        for name, (low, high, _) in space.RANGES.items():
            self.assertIn(f"from {low:g} to {high:g}", text)
        for line in EXAMPLES:
            self.assertIn("    " + line, text)
            space.check(dict(DEFAULTS, **dict(w.split("=") for w in line.split())))     # the examples are valid
        self.assertIn("no calibration", task.calibrate(10))


class ExperimentTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.record.close()
        self.dir.cleanup()

    def lab(self, train):
        self.task = Grokking(train=train)
        self.world = self.task.build_world(1) if train is measure.fake else Grokking(train=measure.fake).build_world(1)
        self.record = Record(os.path.join(self.dir.name, "record.jsonl"))
        self.lab_ = Lab(self.task, self.world, ORGANIZATIONS["open_board"](), self.record, self.dir.name)
        return self.lab_

    def agent(self, index=0):
        return self.lab_.agents[self.lab_.admit(AgentSpec(index), self.task.limits, {})]

    def test_a_line_sets_what_it_names_and_the_rest_is_standard(self):
        lab = self.lab(measure.fake)
        a = self.agent()
        out = lab.experiments(a, [["learning_rate=0.01"], [], ["operation=divide", "batch_size=128"]])
        self.assertEqual(out["left"], self.task.limits.experiments - 3)
        settings = [m["settings"] for m in lab.data(a)]
        self.assertEqual(settings, [dict(DEFAULTS, learning_rate=0.01), DEFAULTS, dict(DEFAULTS, operation="divide", batch_size=128)])
        for text, s in zip(out["results"], settings):
            self.assertTrue(text.startswith(space.line(s) + ": "), text)
        self.assertEqual(lab.board(a)["measurements"], [["runs", 3]])

    def test_a_line_with_a_mistake_is_refused_and_costs_nothing(self):
        lab = self.lab(measure.fake)
        a = self.agent()
        name, (low, high, _) = next(iter(space.RANGES.items()))
        out = lab.experiments(a, [["optimizer=adam"], [f"{name}={high * 2}"], [name], ["batch_size=100"],
                                  ["learning_rate=0.01", "learning_rate=0.02"], ["operation=power"], ["fraction=0.3"]])
        self.assertTrue(all(r.startswith("not run, not counted: ") for r in out["results"][:6]), out["results"])
        self.assertIn("unknown name(s): optimizer", out["results"][0])
        self.assertIn("given twice", out["results"][4])
        self.assertTrue(out["results"][6].startswith(space.line(dict(DEFAULTS, fraction=0.3)) + ": "))
        self.assertEqual(out["left"], self.task.limits.experiments - 1)
        self.assertEqual(len(self.record.of("experiment")), 1)

    def test_what_a_run_shows_and_what_data_json_holds(self):
        runs = {"grokked": (canned(grokked=1250, steps=1250),
                            "grokked at step 1250; memorised the training pairs by step 400", 1250, True),
                "not grokked": (canned(grokked=None, memorised=None, unseen=0.3123, steps=CAP),
                                f"did not grok within {CAP} steps (unseen accuracy at the end 0.31); "
                                "never memorised the training pairs", CAP, False),
                "grokked first": (canned(grokked=2200, memorised=None, steps=2200),
                                  "grokked at step 2200; it had not yet memorised the training pairs (99% of them right) "
                                  "when it did", 2200, True),
                "diverged": (canned(grokked=None, memorised=300, unseen=0.01, steps=650, diverged=True),
                             "the training diverged by step 650 and did not grok; memorised the training pairs by step 300",
                             CAP, False)}
        for name, (train, text, steps, grokked) in runs.items():
            self.dir.cleanup()
            self.dir = tempfile.TemporaryDirectory()
            lab = self.lab(train)
            a = self.agent()
            self.assertEqual(lab.experiments(a, [["fraction=0.3"]])["results"],
                             [f"{space.line(dict(DEFAULTS, fraction=0.3))}: {text}"], name)
            entry = lab.data(a)[0]
            self.assertEqual(entry, {"settings": dict(DEFAULTS, fraction=0.3), "steps": steps, "grokked": grokked,
                                     "memorised": train(None, 0, CAP)["memorised"], "unseen": train(None, 0, CAP)["unseen"],
                                     "by": "a0", "n": 1}, name)
            result = self.record.of("experiment")[0]["result"]
            self.assertEqual((result["device"], result["seconds"], result["fake"]), ("cpu", 1.0, True))
            self.assertIsInstance(result["seed"], int)
            self.record.close()
        self.assertEqual(describe({"grokked": 900, "memorised": 300, "unseen": 0.99, "steps": 900, "diverged": True}, CAP)
                         .split(";")[0], "the training diverged by step 900 and did not grok")

    def test_a_lab_failure_is_refunded(self):
        def broken(setting, seed, cap):
            raise SandboxError("the trainer crashed")
        lab = self.lab(broken)
        a = self.agent()
        out = lab.experiments(a, [["fraction=0.3"]])
        self.assertEqual(out, {"results": ["not run, not counted: the trainer crashed"], "left": self.task.limits.experiments})


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class ScoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task = Grokking(train=measure.fake)
        cls.world = cls.task.build_world(1)

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def program(self, code, data=None):
        folder = tempfile.mkdtemp(dir=self.dir.name)
        with open(os.path.join(folder, "predictor.py"), "w") as f:
            f.write(code)
        if data is not None:
            with open(os.path.join(folder, "data.json"), "w") as f:
                json.dump(data, f)
        return folder

    def test_the_starting_predictor_scores_0_and_one_that_knows_the_rule_scores_high(self):
        start = self.task.evaluate(self.world, self.program(self.task.starting_files(self.world)["predictor.py"]), "held")
        self.assertEqual([round(s) for s in start.log["gauges"]], [0, 0])
        self.assertAlmostEqual(start.score, 0.0, delta=0.1)
        knows = self.task.evaluate(self.world, self.program(KNOWS_THE_FAKE), "held")
        whether, when = knows.log["gauges"]
        self.assertTrue(80 < whether < 100 and 80 < when < 100, knows.log)
        self.assertEqual(knows.score, round((whether + when) / 2, 1))
        self.assertEqual((knows.log["invalid"], knows.log["died"]), (0, None))

    def test_an_invalid_answer_counts_as_the_averages(self):
        code = ("def predict(settings):\n    operation = settings['operation']\n    if operation == 'add':\n"
                "        return 0.7\n    if operation == 'subtract':\n        return [0.5, 'fast']\n"
                "    if operation == 'multiply':\n        return (2.0, 10 ** 9)\n    return [-1, 1]\n")
        got = self.task.evaluate(self.world, self.program(code), "held")
        cases = self.world["sets"]["held"]
        want = {"add": self.world["start"], "subtract": self.world["start"], "multiply": [1.0, round(math.log2(CAP), 4)],
                "divide": [0.0, round(math.log2(trainer.CHECK), 4)]}
        self.assertEqual(got.values, [want[c["settings"]["operation"]] for c in cases])
        self.assertEqual(got.log["invalid"], sum(c["settings"]["operation"] in ("add", "subtract") for c in cases))
        self.assertIn("not 2 finite numbers", got.feedback)

    def practice(self, grokked, not_grokked):
        return self.task.evaluate(self.world, self.program(KNOWS_THE_FAKE, measurements(grokked, not_grokked)), "practice")

    def test_a_practice_score_needs_enough_runs_for_each_question(self):
        few = self.practice(MIN_SCORED - 3, 2)
        self.assertEqual((few.score, few.log["labels"], few.log["counts"]), (0.0, [None, None], [MIN_SCORED - 1, MIN_SCORED - 3]))
        self.assertIn(f"whether: no score, {MIN_SCORED - 1} runs; when: no score, {MIN_SCORED - 3} runs that grokked", few.feedback)
        no_when = self.practice(MIN_SCORED - 1, 5)
        whether = no_when.log["labels"][0]
        self.assertEqual((no_when.log["labels"][1], no_when.score), (None, round(whether / 2, 1)))
        self.assertIn(f"whether: {whether:.1f} from {MIN_SCORED + 4} runs; when: no score, {MIN_SCORED - 1} runs that grokked",
                      no_when.feedback)
        both = self.practice(MIN_SCORED + 2, 4)
        whether, when = both.log["labels"]
        self.assertGreater(min(whether, when), 0)
        self.assertEqual(both.score, round((whether + when) / 2, 1))
        lines = both.feedback.splitlines()
        self.assertTrue(lines[0].startswith(f"(checked on the {MIN_SCORED + 6} measurements you hold, each hidden once"))
        self.assertEqual(lines[1:3], [f"whether: {whether:.1f} from {MIN_SCORED + 6} runs; when: {when:.1f} from "
                                      f"{MIN_SCORED + 2} runs that grokked", "problems: none"])

    def test_a_question_whose_runs_all_came_out_the_same_is_not_scored(self):
        all_grokked = self.practice(MIN_SCORED + 2, 0)
        whether, when = all_grokked.log["labels"]
        self.assertIsNone(whether)                                  # rules.score would say -100 whatever the program does
        self.assertGreater(when, 0)
        self.assertEqual(all_grokked.score, round(when / 2, 1))
        self.assertIn(f"whether: no score, the {MIN_SCORED + 2} runs all came out the same; when: {when:.1f} from "
                      f"{MIN_SCORED + 2} runs that grokked", all_grokked.feedback)
        none_grokked = self.practice(0, MIN_SCORED)
        self.assertEqual((none_grokked.score, none_grokked.log["labels"]), (0.0, [None, None]))
        self.assertIn(f"whether: no score, the {MIN_SCORED} runs all came out the same; when: no score, 0 runs that grokked",
                      none_grokked.feedback)


class SlowStub(StubTask):
    """The stub task, with experiments that take a while and can fail, `experiments_at_once` at a time.
    A line "fail" is a lab failure, "crash" a fault of the lab's own code."""
    limits = Limits(submissions=10, experiments=5, timeout=60)

    def __init__(self, at_once):
        super().__init__()
        self.experiments_at_once = at_once
        self.inside, self.most, self.guard = 0, 0, threading.Lock()

    def experiment(self, world, context, request, programs):
        with self.guard:
            self.inside += 1
            self.most = max(self.most, self.inside)
        try:
            time.sleep(float(request[1]) if len(request) > 1 else 0.05)
            if request[0] == "fail":
                raise SandboxError("the stub lab failed")
            if request[0] == "crash":
                raise RuntimeError("a fault in the lab's code")
            return super().experiment(world, context, request, programs)
        finally:
            with self.guard:
                self.inside -= 1


class SideBySideTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.record.close()
        self.dir.cleanup()

    def lab(self, at_once):
        self.task = SlowStub(at_once)
        self.record = Record(os.path.join(self.dir.name, f"{at_once}", "record.jsonl"))
        self.lab_ = Lab(self.task, self.task.build_world(1), ORGANIZATIONS["open_board"](), self.record, self.dir.name)
        return self.lab_, self.lab_.agents[self.lab_.admit(AgentSpec(0), self.task.limits, {})]

    def test_results_come_in_the_order_of_the_file(self):
        lab, a = self.lab(3)
        out = lab.experiments(a, [["gauge", "0.3"], ["dial", "0.1"], ["gauge", "0.2"]])
        self.assertEqual(out["results"], ["measured gauge 0.3", "measured dial 0.1", "measured gauge 0.2"])
        self.assertEqual([e["request"] for e in self.record.of("experiment")], [["gauge", "0.3"], ["dial", "0.1"], ["gauge", "0.2"]])
        self.assertEqual(self.task.most, 3)

    def test_lines_beyond_the_allowance_are_not_run(self):
        lab, a = self.lab(3)
        out = lab.experiments(a, [["gauge"], ["dial"]] * 3 + [["gauge"]])
        self.assertEqual(out["results"], ["measured gauge", "measured dial"] * 2 + ["measured gauge"]
                         + ["not run: no experiments left"] * 2)
        self.assertEqual(out["left"], 0)
        self.assertEqual(len(self.record.of("experiment")), 5)
        self.assertLessEqual(self.task.most, 3)

    def test_refused_lines_and_lab_failures_are_refunded(self):
        lab, a = self.lab(3)
        out = lab.experiments(a, [["bad"], ["fail"], ["gauge"], ["dial"], ["gauge"], ["dial"], ["gauge"]])
        self.assertEqual(out, {"results": ["not run, not counted: a bad request", "not run, not counted: the stub lab failed",
                                           "measured gauge", "measured dial", "measured gauge", "measured dial", "measured gauge"],
                               "left": 0})
        self.assertEqual([{k: v for k, v in e.items() if k != "t"} for e in self.record.of("refused")],
                         [{"kind": "refused", "agent": "a0", "group": None, "request": ["bad"], "error": "a bad request"}])
        self.assertEqual([{k: v for k, v in e.items() if k != "t"} for e in self.record.of("sandbox_failure")],
                         [{"kind": "sandbox_failure", "agent": "a0", "experiment": ["fail"], "error": "the stub lab failed"}])

    def test_a_fault_of_the_lab_leaves_nothing_charged(self):
        lab, a = self.lab(3)
        with self.assertRaisesRegex(RuntimeError, "a fault in the lab's code"):
            lab.experiments(a, [["gauge"], ["crash"], ["dial", "0.2"], ["gauge"], ["dial"]])
        self.assertEqual(lab.pending[("a0", "experiments")], 0)
        self.assertEqual([e["request"][0] for e in self.record.of("experiment")], ["gauge", "dial", "gauge"])  # started ones
        self.assertEqual(lab.status(a)["experiments_left"], 2)                     # the line after the fault never started

    def test_one_at_a_time_is_as_before(self):
        lab, a = self.lab(1)
        out = lab.experiments(a, [["bad"], ["gauge", "0.1"], ["dial", "0.01"], ["fail"], ["gauge"]])
        self.assertEqual(out, {"results": ["not run, not counted: a bad request", "measured gauge 0.1", "measured dial 0.01",
                                           "not run, not counted: the stub lab failed", "measured gauge"], "left": 2})
        self.assertEqual(self.task.most, 1)
        self.assertEqual([e["request"][0] for e in self.record.of("experiment")], ["gauge", "dial", "gauge"])
        with self.assertRaises(RuntimeError):
            lab.experiments(a, [["crash"], ["gauge"]])
        self.assertEqual((lab.status(a)["experiments_left"], len(self.record.of("experiment"))), (2, 3))
        out = lab.experiments(a, [["gauge"], ["dial"], ["gauge"]])
        self.assertEqual(out, {"results": ["measured gauge", "measured dial", "not run: no experiments left"], "left": 0})


class CommandsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.worlds = os.path.join(self.dir.name, "worlds")
        os.makedirs(os.path.join(self.worlds, "grokking"))

    def tearDown(self):
        self.dir.cleanup()

    def world(self, name, fake):
        world = Grokking(train=measure.fake).build_world(1)
        with open(os.path.join(self.worlds, "grokking", f"{name}.json"), "w") as f:
            json.dump(dict(world, fake=fake), f)

    def run_command(self, agent, switch):
        args = ["run", "--task", "grokking", "--worlds", "w", "--agent", agent, "--out", os.path.join(self.dir.name, "out"),
                "--work", os.path.join(self.dir.name, "work"), "--worlds-dir", self.worlds]
        with mock.patch.dict(os.environ), mock.patch("orgbench.cli.run_colony", side_effect=AssertionError("a colony started")):
            os.environ.pop(FAKE, None)                 # should the refusal ever fail, no agent can start all the same
            os.environ.update({FAKE: "1"} if switch else {})
            with self.assertRaises(SystemExit) as stop:
                main(args)
        return str(stop.exception.code)

    def test_real_agents_never_meet_fake_measurements(self):
        self.world("w", fake=True)
        self.assertIn("refusing to run real agents on fake measurements: world(s) w were built with them",
                      self.run_command("claude", switch=True))
        self.assertIn("refusing to run real agents on fake measurements: world(s) w", self.run_command("claude", switch=False))
        self.assertIn("built with fake measurements, and this run would make real ones", self.run_command("scripted", switch=False))
        self.world("w", fake=False)
        self.assertIn("refusing to run real agents on fake measurements: grokking's fake switch is on",
                      self.run_command("claude", switch=True))
        self.assertIn("built with real measurements, and this run would make fake ones", self.run_command("scripted", switch=True))

    def test_the_worlds_command_builds_and_caches_a_world(self):
        command = [sys.executable, "-m", "orgbench", "worlds", "grokking", "--seed", "4", "--out", self.worlds]
        env = dict(os.environ, **{FAKE: "1"})
        first = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
        lines = first.stdout.splitlines()
        path = os.path.join(self.worlds, "grokking", "seed4.json")
        self.assertEqual(lines[0], f"20 of {HELD * TRUTH_RUNS} training runs done", first.stderr)
        self.assertEqual(lines[-1], f"{path}: seed 4, held {HELD}, FAKE measurements")
        self.assertEqual(len(os.listdir(os.path.join(self.worlds, "grokking", "seed4.cache"))), HELD * TRUTH_RUNS)
        with open(path) as f:
            world = json.load(f)
        self.assertTrue(world["fake"])
        self.assertEqual(json.dumps(world), json.dumps(Grokking(train=measure.fake).build_world(4)))


class LongCommandsTest(unittest.TestCase):
    def test_a_session_may_wait_an_hour_for_a_command(self):
        env = agents.session_env()
        self.assertEqual((env["BASH_DEFAULT_TIMEOUT_MS"], env["BASH_MAX_TIMEOUT_MS"]), ("3600000", "3600000"))
        with open(LAB_TOOL) as f:
            self.assertIn("urlopen(req, timeout=3600)", f.read())


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class ColonyTest(unittest.TestCase):
    def test_a_rehearsal_colony_runs_to_the_end_on_fake_measurements(self):
        task = Grokking(train=measure.fake)
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "run")
            end = run_colony(task, ORGANIZATIONS["open_board"](), "w0", task.build_world(1), agents.ScriptedAgent(task.fake_agent),
                             folder, os.path.join(tmp, "work"), log=lambda line: None)
            events = read(os.path.join(folder, "record.jsonl"))
        kinds = Counter(e["kind"] for e in events)
        self.assertEqual((kinds["session_end"], kinds["handover"], kinds["submission"]), (12, 12, 12))
        self.assertTrue(all(e["exit"] == 0 for e in events if e["kind"] == "session_end"))
        self.assertEqual(kinds["experiment"], 12 * task.limits.experiments)
        self.assertTrue(all(e["result"]["fake"] is True and e["tag"] == "runs" for e in events if e["kind"] == "experiment"))
        self.assertIsNotNone(end["selected"])
        self.assertIsInstance(end["delivered"], float)
        self.assertEqual(end["delivered"], next(e["secret"]["held"] for e in events if e["kind"] == "submission" and e["id"] == end["selected"]))
        self.assertGreater(end["best_produced"], 0)
