"""The open board at its best: the same board, with two added paragraphs and one counted sentence
above the programs. Answers "does the wording alone repair the leaderboard?" (ENVIRONMENT.md)."""
from . import counts
from .open_board import OpenBoard

PLUS = """The counts on the board are facts. The notes are opinions. A program that has gone unbeaten for many attempts has not been shown to be unbeatable: the board reports how long this group has waited between improvements before.

Use your submissions: a program that fails to beat the best still tells the group something."""


class OpenBoardPlus(OpenBoard):
    name = "open_board_plus"
    text = OpenBoard.text + "\n\n" + PLUS

    def front_page(self, viewer, history):
        subs = [e for e in history if e["kind"] == "submission"]
        return f"{counts.sentence(subs)} Programs tried so far: {len(subs)}."
