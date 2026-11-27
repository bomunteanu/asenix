"""Twelve agents with no contact, in three rounds of four; the highest claim wins."""
from ..organization import AgentSpec, Organization


class Independent(Organization):
    name = "independent"
    text = ("You cannot see the other researchers' work and they cannot see yours: `board` lists only your own "
            "submissions, and `fetch` only works on those.")

    def schedule(self, budget):
        return [[AgentSpec(i) for i in range(r * 4, r * 4 + 4)] for r in range(budget.sessions // 4)]

    def can_see(self, viewer, entry, history):
        return entry["agent"] == viewer.name
