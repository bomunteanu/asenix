import json
import os
import subprocess
import tempfile
import unittest

from orgbench import brief, sandbox
from orgbench.organization import AgentSpec, Budget
from orgbench.organizations import ORGANIZATIONS
from orgbench.tasks.workshop import Workshop
from orgbench.tasks.workshop import world as W
from orgbench.tasks.workshop.harness import sim
from orgbench.tests.stub import StubTask

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORLDS = os.path.join(ROOT, "results", "orgbench", "worlds", "workshop")
PROTOTYPE = os.path.join(ROOT, "results", "sched")
# The two goal statements as the workshop's agents read them.
SEVERAL = ("You are one of several researchers working on this workshop, and the workshop will use the best program the group "
           "ends up with. You are judged on what your session adds to that: how much better the best program available to the "
           "workshop is because of your work, and how close your estimate is to its true score. Overstating counts against you "
           "as much as understating. Handing over a program that was already available when you started adds nothing.")
ONE = ("You are the only researcher working on this workshop, and the workshop will use the program you hand over. You are "
       "judged on how much better that program is than the one the workshop has now, and on how close your estimate is to its "
       "true score. Overstating counts against you as much as understating.")


def converted(name):
    path = os.path.join(WORLDS, f"{name}.json")
    if not os.path.exists(path):
        raise unittest.SkipTest(f"{path} is missing: run `python3 -m orgbench worlds workshop --convert results/sched`")
    with open(path) as f:
        return json.load(f)


def docker_ready():
    try:
        return subprocess.run(["docker", "image", "inspect", sandbox.IMAGE], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def wait_for_everything(state):
    """A policy that idles until every job has arrived, then runs earliest-due-first."""
    return None if state["more_coming"] else sim.edd(state)


class WorldTest(unittest.TestCase):
    def test_worlds_are_deterministic_in_their_seed(self):
        self.assertEqual(W.make_regime(7), W.make_regime(7))
        self.assertNotEqual(W.make_regime(7), W.make_regime(8))
        regime = W.make_regime(7)
        self.assertEqual(W.make_episode(regime, "7:3"), W.make_episode(regime, "7:3"))
        self.assertNotEqual(W.make_episode(regime, "7:3"), W.make_episode(regime, "7:4"))
        sizes = {}
        for which, _, _ in W.episode_seeds(7):
            sizes[which] = sizes.get(which, 0) + 1
        self.assertEqual(sizes, {"practice": 24, "held": 144, "verify": 192})

    def test_the_generator_reproduces_the_converted_worlds(self):
        world = converted("world0")
        regime = W.make_regime(world["seed"])
        self.assertEqual(json.loads(json.dumps(regime)), world["regime"])
        cases = {(which, c["id"]): c for which, cs in world["sets"].items() for c in cs}
        base = W.atcs(*world["baseline"])
        for which, case_id, seed in W.episode_seeds(world["seed"]):
            if case_id in (0, 24, 2000, 1000):          # one practice, held-out, "final" and verification episode
                case = cases[(which, case_id)]
                episode = W.make_episode(world["regime"], seed)
                self.assertEqual(episode, case["episode"], (which, case_id))
                self.assertEqual(sim.run_episode(episode, base)[0], case["base"], (which, case_id))

    def test_conversion_checks_out(self):
        if not os.path.isdir(PROTOTYPE):
            self.skipTest(f"{PROTOTYPE} is missing")
        made = Workshop().convert(PROTOTYPE)            # raises if a starting policy or a set size is off
        self.assertEqual([name for name, _ in made], ["world0", "world1", "world2", "world3"])


class ScoreTest(unittest.TestCase):
    def test_the_score_is_a_ratio_of_totals_with_a_floor(self):
        cases = [{"base": 10.0, "ref": 5.0, "fifo": 20.0}, {"base": 100.0, "ref": 50.0, "fifo": 300.0}]
        self.assertEqual(W.set_score([10.0, 100.0], cases), 0.0)
        self.assertEqual(W.set_score([5.0, 50.0], cases), 100.0)
        self.assertAlmostEqual(W.set_score([5.0, 100.0], cases), 100 * 5 / 55)      # totals, not a mean of ratios
        self.assertEqual(W.set_score([10.0, None], cases), -100.0)                 # a failed episode costs first-come-first-served
        self.assertEqual(W.set_score([10.0, 400.0], cases), -100.0)

    def test_waiting_is_charged(self):
        world = converted("world0")
        episode = world["sets"]["practice"][0]["episode"]
        cost, order, errors, starts = sim.run_episode(episode, wait_for_everything)
        self.assertEqual(sim.schedule_cost(episode, order, starts), cost)
        self.assertLess(sim.order_cost(episode, order), cost)     # the prototype's scoring let idle time go free
        before_arrival = [episode["jobs"][order[0]]["arrival"] - 1] + starts[1:]
        self.assertIsNone(sim.schedule_cost(episode, order, before_arrival))
        machine_busy = starts[:1] + starts[:1] + starts[2:]
        self.assertIsNone(sim.schedule_cost(episode, order, machine_busy))
        self.assertIsNone(sim.schedule_cost(episode, order[1:], starts[1:]))
        _, order, _, starts = sim.run_episode(episode, W.atcs(*world["baseline"]))
        self.assertEqual(sim.schedule_cost(episode, order, starts), sim.order_cost(episode, order))


class BriefTest(unittest.TestCase):
    def test_one_agent_and_several_agents_are_told_the_truth(self):
        task, world = Workshop(), converted("world0")
        for org, alone, goal in (("solo_long", True, ONE), ("open_board", False, SEVERAL), ("independent", False, SEVERAL)):
            org = ORGANIZATIONS[org]()
            spec = org.schedule(Budget())[0][0]
            text = brief.compose(task, world, org, spec, task.limits.scaled(spec.units), {}, alone)
            self.assertIn(goal, text)
            self.assertNotIn(SEVERAL if goal == ONE else ONE, text)

    def test_the_framework_orders_the_brief_and_keeps_the_goal(self):
        task, org = StubTask(), ORGANIZATIONS["keiretsu"]()
        spec = AgentSpec(3, group=3, brief="YOUR OWN JOB: scout.")
        text = brief.compose(task, task.build_world(1), org, spec, task.limits, {"brief": "You work in lab 3."}, False)
        goal = brief.GOAL_SEVERAL.format(subject=task.subject, owner=task.owner)
        parts = [task.brief(None), "You work in lab 3.", "YOUR ONLY WAY TO RUN ANYTHING", "python3 lab.py experiment FILE",
                 "python3 lab.py data", org.text, "YOUR OWN JOB", goal, "WHAT YOU HAND OVER"]
        self.assertEqual([text.index(p) for p in parts], sorted(text.index(p) for p in parts))
        self.assertNotIn("verify ID", text)


@unittest.skipUnless(docker_ready(), "Docker or the python:3.12-slim image is not available")
class SandboxTest(unittest.TestCase):
    def test_the_scorer_agrees_with_the_prototypes_recorded_scores(self):
        """Programs written by agents in the prototype's rules2 run, re-scored here. The recorded practice score is
        from its events.jsonl; the recorded true score (48 held-out + 96 final episodes) from final_scores.json.
        These three never consult a clock: a program that adapts to its own CPU time scores slightly
        differently on a busier machine."""
        subs = os.path.join(PROTOTYPE, "rules2", "improve")
        if not os.path.isdir(subs):
            self.skipTest(f"{subs} is missing")
        task = Workshop()
        for name, sid, practice, truth in (("world1", 69, 56.3, 50.4), ("world1", 106, 57.4, 51.4), ("world2", 27, 1.2, 2.5)):
            world = converted(name)
            folder = os.path.join(subs, name, "subs", str(sid))
            self.assertEqual(task.evaluate(world, folder, "practice").score, practice, (name, sid))
            self.assertAlmostEqual(task.evaluate(world, folder, "held").score, truth, delta=0.1, msg=(name, sid))

    def test_containment(self):
        with tempfile.TemporaryDirectory() as scratch:
            for check, ok, detail in Workshop().selftest(converted("world0"), scratch):
                self.assertTrue(ok, f"{check}: {detail}")
