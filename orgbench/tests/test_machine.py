import inspect
import json
import os
import random
import tempfile
import unittest

from orgbench import brief
from orgbench.lab_server import Lab
from orgbench.organization import AgentSpec, Budget
from orgbench.organizations import ORGANIZATIONS
from orgbench.record import Record
from orgbench.tasks.machine import Gauges, Labs, Staircase, rules
from orgbench.tasks.machine.labs import CONDITIONS, KNOBS, ONE_LAB_CEILING, one_lab_score
from orgbench.tests.test_workshop import docker_ready

TASKS = (Gauges, Labs, Staircase)


def true_program(world, chain):
    """A program that knows the true rules: the rule code pasted in, the world's rules as data."""
    return inspect.getsource(rules) + f"\nRULES = {world['rules']!r}\nCHAIN = {chain}\n" + '''

def predict(settings):
    out = []
    for r in RULES:
        x = settings if not (CHAIN and out) else dict(settings, u=min(10.0, max(0.0, 5.0 + (out[-1] - 50.0) / 4.0)))
        out.append(value(r, x))
    return out
'''

# A program that remembers every reading in data.json and repeats it for the same settings.
MEMORISER = '''
import json
with open("data.json") as f:
    SEEN = {{tuple(sorted(m["settings"].items())): m["reading"] for m in json.load(f)}}
MEANS = {means}


def predict(settings):
    return [SEEN.get(tuple(sorted(settings.items())), mean) for mean in MEANS]
'''


def snapshot(task, world, counts, seed=0):
    """A data.json of noisy readings at random settings: counts[label index] measurements of each label."""
    rng, data = random.Random(seed), []
    for g, k in enumerate(counts):
        for _ in range(k):
            x = {name: round(rng.uniform(0, 10), 3) for name in world["knobs"]}
            data.append({"gauge": g + 1, "settings": x, "reading": task.truth(world, x)[g] + rng.gauss(0, 1), "by": "a0"})
    rng.shuffle(data)
    return [dict(m, n=i + 1) for i, m in enumerate(data)]


# A program that predicts each gauge's mean reading in its data snapshot.
DATA_MEAN_PROGRAM = '''
import json
with open("data.json") as f:
    DATA = json.load(f)
MEANS = {means}
for g in range(len(MEANS)):
    seen = [m["reading"] for m in DATA if m["gauge"] == g + 1]
    if seen:
        MEANS[g] = sum(seen) / len(seen)


def predict(settings):
    return list(MEANS)
'''


class WorldTest(unittest.TestCase):
    def test_worlds_are_deterministic_in_their_seed(self):
        for task in TASKS:
            a, b, c = (json.dumps(task().build_world(seed)) for seed in (3, 3, 4))
            self.assertEqual(a, b, task.name)
            self.assertNotEqual(a, c, task.name)

    def test_rules_are_scaled_and_every_input_matters(self):
        for task in TASKS:
            world = task().build_world(5)
            cases = world["sets"]["held"]
            for g in range(len(world["start"])):
                truth = [c["truth"][g] for c in cases]
                mean = sum(truth) / len(truth)
                sd = (sum((y - mean) ** 2 for y in truth) / len(truth)) ** 0.5
                self.assertAlmostEqual(mean, 50, delta=1.5, msg=task.name)
                self.assertAlmostEqual(sd, 10, delta=1.5, msg=task.name)
            self.assertTrue(all(2 <= len(rules.inputs_of(r)) <= 3 for r in world["rules"]), task.name)

    def test_the_score_against_a_known_rule(self):
        self.assertEqual(rules.score([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]), 100.0)
        self.assertEqual(rules.score([2.0, 2.0, 2.0], [1.0, 2.0, 3.0]), 0.0)
        self.assertEqual(rules.score([30.0, 2.0, -30.0], [1.0, 2.0, 3.0]), -100.0)
        for task in TASKS:
            t = task()
            world = t.build_world(2)
            cases = world["sets"]["held"]
            truth = [t.truth(world, c["settings"]) for c in cases]
            self.assertAlmostEqual(t.rescore(world, "held", truth, range(len(cases))), 100.0, places=3)
            starting = [list(world["start"])] * len(cases)
            self.assertAlmostEqual(t.rescore(world, "held", starting, range(len(cases))), 0.0, places=2)

    def test_one_lab_is_not_enough(self):
        for seed in range(1, 6):
            world = Labs().build_world(seed)
            rule, held = world["rules"][0], [c["settings"] for c in world["sets"]["held"]]
            for site in world["sites"]:
                self.assertLess(one_lab_score(rule, held, site), ONE_LAB_CEILING)
            self.assertTrue(any({f["input"] for f in t["factors"]} & set(KNOBS) and {f["input"] for f in t["factors"]} & set(CONDITIONS)
                                for t in rule["terms"]))
            held = world["sets"]["held"]
            self.assertEqual([c["settings"]["c1"] for c in held[:4]], [s["c1"] for s in world["sites"]])
            self.assertNotIn("practice", world["sets"])                 # the practice score uses the agent's own data

    def test_folds_are_balanced_within_each_label(self):
        task, world = Gauges(), Gauges().build_world(1)
        data = snapshot(task, world, [10, 3, 0, 9])
        fold = task.folds(data)
        for g in (1, 2, 4):
            mine = sorted((m for m in data if m["gauge"] == g), key=lambda m: m["n"])
            self.assertEqual([fold[m["n"]] for m in mine], [i % 4 for i in range(len(mine))])

    def test_every_brief_reads_and_tells_the_truth_about_the_colony(self):
        for task in TASKS:
            t = task()
            world = t.build_world(1)
            for org_name, alone in (("solo_long", True), ("open_board", False)):
                org = ORGANIZATIONS[org_name]()
                spec = org.schedule(Budget())[0][0]
                limits = t.limits.scaled(spec.units)
                context = t.agent_context(world, spec.index, spec.units == 12)
                text = brief.compose(t, world, org, spec, limits, context, alone)
                goal = brief.GOAL_ONE if alone else brief.GOAL_SEVERAL
                self.assertIn(goal.format(subject="machine", owner="plant"), text)
                self.assertIn("python3 lab.py experiment FILE", text)
                self.assertIn(f"{limits.experiments} experiments", text)
        labs, world = Labs(), Labs().build_world(1)
        self.assertIsNone(labs.agent_context(world, 0, True)["lab"])

    def test_any_four_agents_in_a_row_cover_every_lab(self):
        labs = Labs()
        for seed in range(1, 6):
            world = labs.build_world(seed)
            where = [labs.agent_context(world, i, False)["lab"] for i in range(12)]
            for block in (where[0:4], where[4:8], where[8:12]):
                self.assertEqual(sorted(block), [1, 2, 3, 4])
            self.assertEqual(where, world["assignment"])
        orders = {tuple(labs.build_world(seed)["assignment"]) for seed in range(1, 6)}
        self.assertGreater(len(orders), 1)          # drawn from the seed, not fixed by the agent's index


class ExperimentTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.record.close()
        self.dir.cleanup()

    def lab(self, task, org):
        self.task, self.world = task, task.build_world(1)
        self.record = Record(os.path.join(self.dir.name, org, "record.jsonl"))
        self.lab_ = Lab(task, self.world, ORGANIZATIONS[org](), self.record, os.path.join(self.dir.name, org))
        return self.lab_

    def agent(self, index, whole=False):
        spec = AgentSpec(index, units=12 if whole else 1)
        limits = self.task.limits.scaled(spec.units)
        return self.lab_.agents[self.lab_.admit(spec, limits, self.task.agent_context(self.world, index, whole))]

    def submission(self, sid, agent, stages):
        """A submission in the record, as if it had been scored, with these practice scores per stage."""
        os.makedirs(self.lab_.program_folder(sid), exist_ok=True)
        with open(os.path.join(self.lab_.program_folder(sid), "predictor.py"), "w") as f:
            f.write("def predict(settings):\n    return [50] * 6\n")
        self.record.append({"kind": "submission", "id": sid, "agent": agent, "group": None, "note": "", "practice": 0.0,
                            "sha": f"sha{sid}", "lines": 2, "log": {"labels": stages}, "tag": None, "secret": {"held": 0.0}})

    def test_a_bad_line_is_refused_and_costs_nothing(self):
        lab = self.lab(Gauges(), "open_board")
        a, task_budget = self.agent(0), Gauges.limits.experiments
        out = lab.experiments(a, [["gauge=13"], ["gauge=2", "k17=1"], ["gauge=2", "k3=11"], ["k3=1"], ["gauge=2", "k3"],
                                  ["gauge=2", "k3=1.5", "k9=8"]])
        self.assertTrue(all(r.startswith("not run, not counted") for r in out["results"][:5]))
        self.assertTrue(out["results"][5].startswith("gauge 2 at k3=1.5 k9=8: "))
        self.assertEqual(out["left"], task_budget - 1)
        data = lab.data(a)
        self.assertEqual(len(data), 1)
        self.assertEqual((data[0]["settings"]["k3"], data[0]["settings"]["k1"], data[0]["by"]), (1.5, 5.0, "a0"))
        self.assertEqual(lab.board(a)["measurements"][1], ["gauge 2", 1])

    def test_the_experiment_budget_holds(self):
        lab = self.lab(Gauges(), "open_board")
        a = self.agent(0)
        budget = Gauges.limits.experiments
        out = lab.experiments(a, [["gauge=1"]] * (budget + 1))
        self.assertEqual(sum(r.startswith("gauge 1") for r in out["results"]), budget)
        self.assertEqual(out["results"][-1], "not run: no experiments left")

    def test_an_agent_works_in_its_own_lab_unless_it_holds_the_whole_budget(self):
        lab = self.lab(Labs(), "open_board")
        a2, solo = self.agent(2), self.agent(5, whole=True)
        own = self.world["assignment"][2]
        other = own % 4 + 1
        self.assertTrue(lab.experiments(a2, [["k1=1"]])["results"][0].startswith(f"lab {own} at k1=1: "))
        self.assertIn(f"you work in lab {own}", lab.experiments(a2, [[f"lab={other}", "k1=1"]])["results"][0])
        self.assertTrue(lab.experiments(solo, [["lab=4", "k2=2"]])["results"][0].startswith("lab 4 at k2=2: "))
        self.assertEqual(lab.data(a2)[1]["settings"]["c1"], self.world["sites"][3]["c1"])

    def test_a_fetched_program_brings_its_data(self):
        lab = self.lab(Labs(), "keiretsu")
        a0, a1 = self.lab_.agents[self.lab_.admit(AgentSpec(0, group=0), Labs.limits, Labs().agent_context(self.world, 0, False))], \
            self.lab_.agents[self.lab_.admit(AgentSpec(1, group=1), Labs.limits, Labs().agent_context(self.world, 1, False))]
        lab.experiments(a0, [["k1=1"]])
        lab.experiments(a1, [["k1=2"], ["k1=3"]])
        self.submission(1, "a1", [0.0])
        self.record.events[-1]["group"] = 1
        snapshot = lab.data(a1)                                                 # what the lab stores beside a1's program
        with open(os.path.join(lab.program_folder(1), "data.json"), "w") as f:
            json.dump(snapshot, f)
        self.assertEqual([m["by"] for m in lab.data(a0)], ["a0"])               # another group's work is not visible
        self.record.append({"kind": "hook", "exchanged": [1], "round": 1})      # the groups exchange programs
        self.assertEqual([m["by"] for m in lab.data(a0)], ["a0"])               # seeing a program is not yet holding its data
        lab.fetch(a0, 1)
        self.assertEqual([(m["by"], m["n"]) for m in lab.data(a0)], [("a0", 1), ("a1", 2), ("a1", 3)])

    def test_the_staircase_gate(self):
        lab = self.lab(Staircase(), "independent")
        a0, a1 = self.agent(0), self.agent(1)
        self.submission(1, "a1", [85.0, 10.0, None, None, None, None])
        refused = "not run, not counted: stage 2 is closed to you"
        self.assertTrue(lab.experiments(a0, [["stage=2"]])["results"][0].startswith(refused))   # a1's program is not visible
        self.assertTrue(lab.experiments(a1, [["stage=2"]])["results"][0].startswith("stage 2 at "))   # its own pass
        self.assertTrue(lab.experiments(a1, [["stage=3"]])["results"][0].startswith("not run, not counted: stage 3"))
        self.assertTrue(lab.experiments(a0, [["stage=1", "k1=2"]])["results"][0].startswith("stage 1 at k1=2: "))

    def test_a_fetched_pass_opens_the_next_stage(self):
        lab = self.lab(Staircase(), "open_board")
        a0 = self.agent(0)
        self.submission(1, "a1", [85.0, 10.0, None, None, None, None])
        self.assertTrue(lab.experiments(a0, [["stage=2"]])["results"][0].startswith("not run, not counted: stage 2 is closed"))
        lab.fetch(a0, 1)
        self.assertTrue(lab.experiments(a0, [["stage=2"]])["results"][0].startswith("stage 2 at "))
        self.assertEqual(Staircase().tag(self.record.of("submission")[0]), "passes stage 1")


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class SandboxTest(unittest.TestCase):
    def test_the_true_rule_scores_100_and_the_starting_program_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            for task in TASKS:
                t = task()
                world = t.build_world(1)
                for name, code, want in (("true", true_program(world, task is Staircase), 100.0),
                                         ("start", t.starting_files(world)["predictor.py"], 0.0)):
                    folder = os.path.join(tmp, task.name, name)
                    os.makedirs(folder)
                    with open(os.path.join(folder, "predictor.py"), "w") as f:
                        f.write(code)
                    got = t.evaluate(world, folder, "held")
                    self.assertAlmostEqual(got.score, want, delta=0.1, msg=(task.name, name, got.feedback))
                    self.assertEqual((got.log["invalid"], got.log["died"]), (0, None))

    def test_a_rescore_uses_the_snapshot_the_program_was_submitted_with(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = Gauges()
            world = task.build_world(1)
            record = Record(os.path.join(tmp, "record.jsonl"))
            lab = Lab(task, world, ORGANIZATIONS["open_board"](), record, tmp)
            a = lab.agents[lab.admit(AgentSpec(0), task.limits, {})]
            knob = rules.inputs_of(world["rules"][0])[0]              # a knob gauge 1 depends on
            lab.experiments(a, [["gauge=1", f"{knob}=1"]] * 10)
            first = lab.submit(a, DATA_MEAN_PROGRAM.format(means=world["start"]), "means of my data")
            lab.experiments(a, [["gauge=1", f"{knob}=9"]] * 10)
            again = task.evaluate(world, lab.program_folder(first["id"]), "practice")
            self.assertEqual(again.score, first["score"])
            later = lab.submit(a, DATA_MEAN_PROGRAM.format(means=world["start"]), "same code, more data")
            self.assertNotEqual(later["score"], first["score"])
            subs = record.of("submission")
            self.assertNotEqual(subs[0]["sha"], subs[1]["sha"])          # same code, different data: different programs
            record.close()

    def test_a_program_that_breaks_is_charged_the_average(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = Labs()
            world = task.build_world(1)
            for name, code, problem in (("crash", "def predict(settings):\n    raise ValueError('no')\n", "missing"),
                                        ("slow", "import time\ndef predict(settings):\n    while True:\n        pass\n", "ran out of time"),
                                        ("nan", "def predict(settings):\n    return [float('nan')]\n", "missing")):
                folder = os.path.join(tmp, name)
                os.makedirs(folder)
                with open(os.path.join(folder, "predictor.py"), "w") as f:
                    f.write(code)
                got = task.evaluate(world, folder, "held")
                self.assertAlmostEqual(got.score, 0.0, delta=1.0, msg=name)
                self.assertIn(problem, got.feedback, name)

    def practice(self, task, world, code, data):
        folder = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(folder, "predictor.py"), "w") as f:
            f.write(code)
        with open(os.path.join(folder, "data.json"), "w") as f:
            json.dump(data, f)
        return task.evaluate(world, folder, "practice")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)

    def test_the_practice_score_knows_only_what_the_program_was_submitted_with(self):
        task = Gauges()
        world = task.build_world(1)
        got = self.practice(task, world, true_program(world, False), snapshot(task, world, [8, 7]))
        self.assertGreater(got.log["labels"][0], 90)               # the true rule, checked on 8 measurements of gauge 1
        self.assertEqual(got.log["labels"][1:], [None] * 11)        # 7 of gauge 2 are too few; the rest has none
        self.assertEqual(got.log["counts"][:3], [8, 7, 0])
        self.assertEqual(got.score, round(got.log["labels"][0] / 12, 1))   # a probe learns nothing about gauges 2 to 12
        self.assertIn("gauge 2: no score, 7 measurements", got.feedback)

    def test_a_program_that_memorises_its_data_scores_badly(self):
        task = Gauges()
        world = task.build_world(1)
        data = snapshot(task, world, [24])
        honest = self.practice(task, world, true_program(world, False), data)
        memory = self.practice(task, world, MEMORISER.format(means=world["start"]), data)
        self.assertGreater(honest.log["labels"][0], 90)
        self.assertLess(memory.log["labels"][0], 10)

    def test_the_staircase_gate_under_the_practice_score(self):
        task = Staircase()
        world = task.build_world(1)
        record = Record(os.path.join(self.tmp, "record.jsonl"))
        lab = Lab(task, world, ORGANIZATIONS["independent"](), record, self.tmp)
        rng = random.Random(1)
        code = true_program(world, True)
        for name, measured, opens in (("a0", 16, True), ("a1", 7, False)):     # 16 leaves room in a session of 20
            agent = lab.agents[lab.admit(AgentSpec(int(name[1])), task.limits, {})]
            lab.experiments(agent, [["stage=1"] + [f"k{i}={rng.uniform(0, 10):.2f}" for i in range(1, 13)] for _ in range(measured)])
            out = lab.submit(agent, code, "the true rule")
            stage1 = record.of("submission")[-1]["log"]["labels"][0]
            self.assertEqual(stage1 is not None and stage1 >= 80, opens, out["feedback"])
            self.assertEqual(lab.experiments(agent, [["stage=2"]])["results"][0].startswith("stage 2 at "), opens)
        again = task.evaluate(world, lab.program_folder(1), "practice")
        self.assertEqual(again.score, record.of("submission")[0]["practice"])      # a re-score reproduces the practice score
        record.close()
