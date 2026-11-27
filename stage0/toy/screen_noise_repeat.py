"""Repeat of the noise screen on 20 new worlds (5100-5119) and on both world families.

Same regimes and settings as screen_noise_scale.py; nothing was changed after
seeing the first noise screen. Usage: python3 stage0/toy/screen_noise_repeat.py
"""
import json
import os
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import toy_hub as T  # noqa: E402

REGIMES = {
    "random": {"show": "random"},
    "leaderboard": {"show": "top", "rank": "obs"},
    "soft leaderboard": {"show": "soft", "rank": "obs", "tau": 3.0},
    "leaderboard on pooled trail": {"show": "top", "rank": "field"},
    "soft on pooled trail": {"show": "soft", "rank": "field", "tau": 3.0},
    "oracle leaderboard (true score)": {"show": "top", "rank": "true"},
}

if __name__ == "__main__":
    out = {}
    with Pool(10) as pool:
        for family in ("deceptive", "smooth"):
            for sigma in (3.0, 6.0):
                out[f"{family}/sigma={sigma}"] = T.compare(
                    pool, f"REPEAT on 20 new worlds: {family}, noise sd {sigma}",
                    REGIMES, range(5100, 5120), [1, 2, 3], "leaderboard", family=family, sigma=sigma)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "results", "stage0", "toy_noise_repeat.json")
    json.dump(out, open(path, "w"), indent=1)
