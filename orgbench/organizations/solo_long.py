"""One agent with the whole budget: a single session worth twelve. Answers "why a group at all"."""
from ..organization import AgentSpec, Organization


class SoloLong(Organization):
    name = "solo_long"
    text = "`board` lists your own submissions, and `fetch` works on those."

    def schedule(self, budget):
        return [[AgentSpec(0, units=budget.sessions)]]
