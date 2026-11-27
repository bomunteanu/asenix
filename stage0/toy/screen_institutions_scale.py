"""Do the institutional results at 16 agents hold with more agents?

Same regimes as institutions.py, noise sd 6, 25 rounds, with 16, 64 and 256
agents (so 400, 1600 and 6400 evaluations). Fresh worlds 9700-9707.
Usage: python3 stage0/toy/screen_institutions_scale.py
"""
import json
import os
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import institutions as I  # noqa: E402

if __name__ == "__main__":
    out = {}
    with Pool(10) as pool:
        for ants in (16, 64, 256):
            regimes = {
                "list (leaderboard)": I.LIST,
                "list fed precise readings": {"kind": "colony", "show": "top", "rank": "obs", "precise": True},
                "ordo (check it yourself)": {"kind": "ordo"},
                f"groups of 4 ({ants // 4} groups)": {"kind": "keiretsu", "groups": ants // 4},
                f"one group of {ants}": {"kind": "keiretsu", "groups": 1},
                "open market, honest": {"kind": "market"},
                "sealed market, honest": {"kind": "sealed"},
                "sealed, opportunists + verifier at sale": {"kind": "sealed", "sellers": "opportunist", "verifier": "sale", "neutral": True},
            }
            out[str(ants)] = I.compare(pool, f"{ants} AGENTS x 25 rounds, noise sd 6", regimes, range(9700, 9708), [1, 2],
                                       "list (leaderboard)", sigma=6.0, ants=ants)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "results", "stage0", "toy_institutions_scale.json")
    json.dump(out, open(path, "w"), indent=1)
