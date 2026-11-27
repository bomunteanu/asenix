"""Twelve agents on one open board, in three rounds of four: everyone sees everything."""
from ..organization import AgentSpec, Organization


class OpenBoard(Organization):
    name = "open_board"
    text = ("Other researchers are working on the same problem. `board` lists the best programs anyone has submitted, "
            "with their practice scores and notes, and the latest hand-over notes; `fetch ID` saves any listed program "
            "into your folder so you can read it and build on it. Look at the board before you start; they will see "
            "your submissions and your hand-over note.")

    def schedule(self, budget):
        return [[AgentSpec(i) for i in range(r * 4, r * 4 + 4)] for r in range(budget.sessions // 4)]
