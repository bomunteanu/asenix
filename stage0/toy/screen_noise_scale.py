"""Two screens on the toy hub: noisy results, and very large colonies.

Regimes and settings below were fixed before the first run. Worlds are fresh
(5000+ for noise, 6000+ for scale): not used by calibration, the hub batches or
earlier screens.

Usage: python3 stage0/toy/screen_noise_scale.py [check|noise|scale]
"""
import json
import os
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import toy_hub as T  # noqa: E402

RANDOM = {"show": "random"}
LEADERBOARD = {"show": "top", "rank": "obs"}
SOFT3 = {"show": "soft", "rank": "obs", "tau": 3.0}

NOISE_REGIMES = {
    "random": RANDOM,
    "leaderboard": LEADERBOARD,
    "soft leaderboard": SOFT3,
    "oracle leaderboard (true score)": {"show": "top", "rank": "true"},
    "leaderboard + replicate 25%": {"show": "top", "rank": "shrink", "replicate": 0.25},
    "leaderboard + replicate 50%": {"show": "top", "rank": "shrink", "replicate": 0.50},
    "soft + replicate 25%": {"show": "soft", "rank": "shrink", "tau": 3.0, "replicate": 0.25},
    "leaderboard on pooled trail": {"show": "top", "rank": "field"},
    "soft on pooled trail": {"show": "soft", "rank": "field", "tau": 3.0},
}
SCALE_REGIMES = {
    "random": RANDOM,
    "leaderboard": LEADERBOARD,
    "soft leaderboard": SOFT3,
    "soft, wider (tau 10)": {"show": "soft", "rank": "obs", "tau": 10.0},
    "soft + use penalty": {"show": "soft", "rank": "obs", "tau": 3.0, "use_penalty": True},
    "soft wider + use penalty": {"show": "soft", "rank": "obs", "tau": 10.0, "use_penalty": True},
}

if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "check"
    out = {}
    with Pool(10) as pool:
        if what == "check":
            # Must reproduce the hub's primary batch: random 0.440, leaderboard 0.174.
            T.compare(pool, "check against the hub (worlds 100-109): hub had random 0.440, leaderboard 0.174",
                      {"random": RANDOM, "leaderboard": LEADERBOARD, "soft leaderboard": SOFT3},
                      range(100, 110), [1, 2, 3], "leaderboard")
        if what == "noise":
            for sigma in (0.0, 3.0, 6.0, 12.0):
                out[f"sigma={sigma}"] = T.compare(
                    pool, f"NOISE sd {sigma} points (the optimum is about 82 points above a typical random result)",
                    NOISE_REGIMES, range(5000, 5010), [1, 2, 3], "leaderboard", sigma=sigma)
        if what == "scale":
            for ants in (16, 64, 256, 1024):
                out[f"{ants}x25"] = T.compare(pool, f"SCALE: {ants} ants x 25 rounds ({ants * 25} evaluations)",
                                              SCALE_REGIMES, range(6000, 6008), [1, 2], "leaderboard", ants=ants, rounds=25)
            for ants, rounds in ((64, 100), (256, 25), (1024, 6)):
                out[f"{ants}x{rounds}"] = T.compare(pool, f"SCALE at a fixed ~6400 evaluations: {ants} ants x {rounds} rounds",
                                                    SCALE_REGIMES, range(6000, 6008), [1, 2], "leaderboard", ants=ants, rounds=rounds)
    if out:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "results", "stage0", f"toy_{what}.json")
        json.dump(out, open(path, "w"), indent=1)
