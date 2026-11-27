"""The open board with narrower rounds: twelve agents in six rounds of two instead of three rounds of
four. Same record, same text, same total work; only how many arrive at once changes. It measures
how much of a leaderboard's loss comes from agents who arrive together doing the same thing."""
from ..organization import AgentSpec
from .open_board import OpenBoard


class OpenBoardPairs(OpenBoard):
    name = "open_board_pairs"

    def schedule(self, budget):
        return [[AgentSpec(i) for i in range(r * 2, r * 2 + 2)] for r in range(budget.sessions // 2)]
