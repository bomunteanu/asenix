"""Four groups of three, one member of each group per round, so each group is a chain of
successors. A group sees only its own work, except that before the last round each
group's best program (by practice score) becomes visible to every group."""
from ..organization import AgentSpec, Organization

GROUPS = 4


class Keiretsu(Organization):
    name = "keiretsu"
    text = ("You belong to a group of researchers working on the same problem. `board` lists your group's programs, "
            "with their practice scores and notes, and your group's hand-over notes. Other groups work separately and "
            "you do not see their work, except that at set points the groups exchange their single best program; those "
            "then appear on your board too. `fetch ID` saves any listed program into your folder so you can read it and "
            "build on it. Look at the board before you start; your group will see your submissions and your hand-over note.")

    def schedule(self, budget):
        rounds = budget.sessions // GROUPS
        return [[AgentSpec(r * GROUPS + g, group=g) for g in range(GROUPS)] for r in range(rounds)]

    def can_see(self, viewer, entry, history):
        if entry["group"] == viewer.group:
            return True
        return entry["kind"] == "submission" and any(entry["id"] in e.get("exchanged", ()) for e in history if e["kind"] == "hook")

    def between_rounds(self, finished, total, history):
        if finished != total - 2:
            return []
        best = {}
        for e in history:
            if e["kind"] == "submission" and (e["group"] not in best or e["practice"] > best[e["group"]]["practice"]):
                best[e["group"]] = e
        return [{"exchanged": sorted(s["id"] for s in best.values())}]
