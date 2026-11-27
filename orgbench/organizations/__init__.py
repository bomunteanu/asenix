"""The organizations. To add one: write a module here with an Organization subclass and add one line below."""
from .independent import Independent
from .keiretsu import Keiretsu
from .library import Library
from .lines import Lines
from .open_board import OpenBoard
from .open_board_pairs import OpenBoardPairs
from .open_board_plus import OpenBoardPlus
from .relay import Relay
from .solo_long import SoloLong

ORGANIZATIONS = {
    "solo_long": SoloLong,
    "independent": Independent,
    "open_board": OpenBoard,
    "keiretsu": Keiretsu,
    "lines": Lines,
    "open_board_plus": OpenBoardPlus,
    "open_board_pairs": OpenBoardPairs,
    "relay": Relay,
    "library": Library,
}

# The three reference organizations every new one is compared with (SPEC section 6).
REFERENCES = ("solo_long", "independent", "open_board")
