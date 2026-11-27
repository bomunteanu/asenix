import unittest

from orgbench.organization import AgentSpec, Budget, Organization, validate
from orgbench.organizations import ORGANIZATIONS
from orgbench.task import Limits


def sub(sid, agent, group=None, practice=10.0):
    return {"kind": "submission", "id": sid, "agent": agent, "group": group, "practice": practice, "sha": f"sha{sid}"}


def note(agent, sid, group=None, estimate=10.0):
    return {"kind": "handover", "agent": agent, "group": group, "id": sid, "estimate": estimate}


class ScheduleTest(unittest.TestCase):
    def test_every_organization_fits_the_budget(self):
        for name, cls in ORGANIZATIONS.items():
            org = cls()
            self.assertEqual(org.name, name)
            rounds = validate(org.schedule(Budget()), Budget())
            self.assertEqual(sum(s.units for r in rounds for s in r), 12, name)

    def test_shapes(self):
        solo = ORGANIZATIONS["solo_long"]().schedule(Budget())
        self.assertEqual([[(s.index, s.units) for s in r] for r in solo], [[(0, 12)]])
        for name in ("independent", "open_board", "keiretsu"):
            rounds = ORGANIZATIONS[name]().schedule(Budget())
            self.assertEqual([len(r) for r in rounds], [4, 4, 4], name)
        keiretsu = ORGANIZATIONS["keiretsu"]().schedule(Budget())
        self.assertEqual([[s.group for s in r] for r in keiretsu], [[0, 1, 2, 3]] * 3)

    def test_over_budget_schedules_are_rejected(self):
        b = Budget()
        bad = {
            "too many units": [[AgentSpec(i) for i in range(13)]],
            "too many rounds": [[AgentSpec(i)] for i in range(7)],
            "one agent worth thirteen": [[AgentSpec(0, units=13)]],
            "an agent twice": [[AgentSpec(0)], [AgentSpec(0)]],
            "an empty round": [[AgentSpec(0)], []],
            "no rounds": [],
            "zero units": [[AgentSpec(0, units=0)]],
            "not an AgentSpec": [[{"index": 0}]],
        }
        for why, schedule in bad.items():
            with self.assertRaises(ValueError, msg=why):
                validate(schedule, b)
        validate([[AgentSpec(0, units=6)], [AgentSpec(1, units=6)]], b)

    def test_the_long_session_gets_twelve_times_the_limits(self):
        one, twelve = Limits(), Limits().scaled(12)
        self.assertEqual(twelve.submissions, 12 * one.submissions)
        self.assertEqual(twelve.experiments, 12 * one.experiments)
        self.assertEqual(twelve.verify_cost, one.verify_cost)
        self.assertEqual(twelve.timeout, 12 * one.timeout)
        self.assertEqual(twelve.dollars, 12 * one.dollars)
        self.assertEqual(twelve.cpu_seconds, one.cpu_seconds)


class VisibilityTest(unittest.TestCase):
    def setUp(self):
        self.history = [sub(1, "a0", 0), sub(2, "a1", 1), note("a1", 2, 1), sub(3, "a4", 0, practice=30.0)]

    def sees(self, org, viewer, history=None):
        history = self.history if history is None else history
        return {(e["kind"], e["id"]) for e in history if e["kind"] in ("submission", "handover") and org.can_see(viewer, e, history)}

    def test_solo_long_sees_its_own_work(self):
        org = ORGANIZATIONS["solo_long"]()
        history = [sub(1, "a0"), note("a0", 1)]
        self.assertEqual(self.sees(org, AgentSpec(0, units=12), history), {("submission", 1), ("handover", 1)})

    def test_independent_agents_see_only_their_own(self):
        org = ORGANIZATIONS["independent"]()
        self.assertEqual(self.sees(org, AgentSpec(0)), {("submission", 1)})
        self.assertEqual(self.sees(org, AgentSpec(1)), {("submission", 2), ("handover", 2)})
        self.assertEqual(self.sees(org, AgentSpec(9)), set())

    def test_open_board_shows_everything(self):
        org = ORGANIZATIONS["open_board"]()
        self.assertEqual(self.sees(org, AgentSpec(9)), {("submission", 1), ("submission", 2), ("handover", 2), ("submission", 3)})

    def test_keiretsu_groups_see_their_own_until_the_exchange(self):
        org = ORGANIZATIONS["keiretsu"]()
        a8 = AgentSpec(8, group=0)
        self.assertEqual(self.sees(org, a8), {("submission", 1), ("submission", 3)})
        self.assertEqual(org.between_rounds(0, 3, self.history), [])
        exchange = org.between_rounds(1, 3, self.history)
        self.assertEqual(exchange, [{"exchanged": [2, 3]}])         # each group's best program
        after = self.history + [{**exchange[0], "kind": "hook", "round": 1}]
        # group 1's best program is now visible to group 0; its hand-over note is not
        self.assertEqual(self.sees(org, a8, after), {("submission", 1), ("submission", 2), ("submission", 3)})
        self.assertEqual(self.sees(org, AgentSpec(9, group=1), after), {("submission", 2), ("handover", 2), ("submission", 3)})

    def test_default_selection_takes_the_highest_latest_claim(self):
        history = [note("a0", 1, estimate=50.0), note("a1", 2, estimate=20.0), note("a0", 3, estimate=10.0)]
        self.assertEqual(Organization().select(history), 2)
        self.assertIsNone(Organization().select([]))
