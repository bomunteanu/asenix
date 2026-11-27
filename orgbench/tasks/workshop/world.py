"""Secret worlds for the workshop, the clairvoyant reference, and the score.

A world is a hidden regime: how many job families there are and how costly it
is to switch between them, how busy the shop is, whether arrivals come in
family runs or rush hours, how much slack due times leave, and how weights
relate to everything else. Nobody is told the regime. Every episode of a world
is drawn from it; the three sets differ only in which episodes they hold.

A policy's score on a set of episodes is the share of the achievable saving it
captures, on total cost over the set:
    0   = the workshop's current policy, which every agent is handed as a
          starting point: the textbook index rule with its two settings tuned
          to the world on 150 episodes of its own
    100 = the best schedules known by a long search that knows every future
          arrival in advance (a clairvoyant). No policy that has to decide
          without seeing the future is expected to reach it.
Negative means worse than the textbook rule; the floor is -100.

Building a world runs the tuning and the clairvoyant in a process pool, so the
code that calls `build` must sit under `if __name__ == "__main__":` (macOS
starts pool workers by importing the main module afresh).
"""
import math
import multiprocessing
import os
import random
import time

from .harness import sim

N_JOBS = 300
FLOOR = -100.0             # far worse than the textbook rule


def episode_seeds(seed):
    """Every episode of a world: (set, case id, episode seed).

    The seeds and ids are those of the prototype, so a world built here from a
    seed holds the same episodes as the prototype's world of that seed:
    practice = its 24 practice episodes; held = its 48 held-out episodes plus
    the 96 "final" episodes; verify = its 192 verification episodes."""
    out = [("practice", k, f"{seed}:{k}") for k in range(24)]
    out += [("held", k, f"{seed}:{k}") for k in range(24, 72)]
    out += [("held", 2000 + k, f"{seed}:final:{k}") for k in range(96)]
    out += [("verify", 1000 + k, f"{seed}:verify:{k}") for k in range(192)]
    return out


def make_regime(seed):
    rng = random.Random(f"shop-regime:{seed}")
    f = rng.randint(3, 6)
    dur_mean = [rng.uniform(5.0, 30.0) for _ in range(f)]
    mean_d = sum(dur_mean) / f
    scale = rng.uniform(0.3, 1.8) * mean_d                 # how costly a family switch is
    setup = [[0 if a == b else max(1, round(rng.uniform(0.4, 1.6) * scale)) for b in range(f)] for a in range(f)]
    tight = rng.random() < 0.5
    return {
        "families": f, "setup": setup, "dur_mean": dur_mean, "dur_cv": rng.uniform(0.25, 0.6),
        "family_share": [rng.uniform(0.5, 2.0) for _ in range(f)],
        "utilisation": rng.uniform(0.80, 0.95),
        "run_persistence": rng.choice([0.0, 0.0, rng.uniform(0.5, 0.9)]),    # arrivals in family runs
        "rush_amplitude": rng.choice([0.0, rng.uniform(0.3, 0.7)]),          # rush hours
        "rush_period": rng.uniform(40.0, 100.0),
        "slack": (rng.uniform(1.5, 2.5), rng.uniform(3.0, 5.0)) if tight else (rng.uniform(3.0, 5.0), rng.uniform(7.0, 12.0)),
        "family_slack": [rng.uniform(0.6, 1.5) for _ in range(f)],
        "weight_rule": rng.choice(["random", "short_heavy", "family", "tight_heavy"]),
        "family_weight": [rng.uniform(1.0, 10.0) for _ in range(f)],
    }


def make_episode(regime, seed, n=N_JOBS):
    rng = random.Random(f"shop-episode:{seed}")
    f = regime["families"]
    share = regime["family_share"]
    mean_dur = sum(d * s for d, s in zip(regime["dur_mean"], share)) / sum(share)
    off = [regime["setup"][a][b] for a in range(f) for b in range(f) if a != b]
    gap = (mean_dur + 0.35 * sum(off) / len(off)) / regime["utilisation"]   # mean time between arrivals
    t, fam, jobs = 0.0, rng.choices(range(f), weights=share)[0], []
    for i in range(n):
        rate = 1.0 + regime["rush_amplitude"] * math.sin(2 * math.pi * t / (regime["rush_period"] * gap))
        t += rng.expovariate(rate / gap)
        if rng.random() >= regime["run_persistence"]:
            fam = rng.choices(range(f), weights=share)[0]
        dur = max(1, round(rng.lognormvariate(math.log(regime["dur_mean"][fam]), regime["dur_cv"])))
        k = rng.uniform(*regime["slack"]) * regime["family_slack"][fam]
        due = round(t + dur * k)
        rule = regime["weight_rule"]
        if rule == "random":
            w = rng.uniform(1, 10)
        elif rule == "short_heavy":
            w = 10 - 9 * min(1.0, dur / (2 * mean_dur)) + rng.uniform(-1.5, 1.5)
        elif rule == "family":
            w = regime["family_weight"][fam] + rng.uniform(-1.5, 1.5)
        else:
            lo, hi = regime["slack"]
            w = 10 - 9 * (k / regime["family_slack"][fam] - lo) / (hi - lo) + rng.uniform(-1.5, 1.5)
        jobs.append({"id": i, "arrival": round(t, 2), "family": fam, "duration": dur, "due": due,
                     "weight": int(min(10, max(1, round(w))))})
    return {"families": f, "setup": regime["setup"], "jobs": jobs}


def set_score(costs, cases):
    """Score of a policy on a set of episodes: the share of the achievable saving it captures.
    100 * (textbook total - policy total) / (textbook total - clairvoyant total). An episode
    the policy failed outright (cost None) is charged at first-come-first-served cost.
    Totals, not a mean of per-episode ratios: one episode with little to gain cannot swing it."""
    base = sum(c["base"] for c in cases)
    ref = sum(c["ref"] for c in cases)
    tot = sum(max(c["fifo"], c["base"]) if x is None else x for x, c in zip(costs, cases))
    return max(FLOOR, 100.0 * (base - tot) / (base - ref))


def saved_pct(cost, case):
    """Per-episode feedback: percent of the textbook rule's cost saved (negative = worse)."""
    if cost is None:
        return -999.0
    return round(100.0 * (case["base"] - cost) / max(1e-9, case["base"]), 1)


# ── textbook policies, for tuning and as starting points for the clairvoyant ──

def wspt(state):
    return max(state["waiting"], key=lambda j: j["weight"] / j["duration"])["id"]


def atcs(k1, k2):
    """Apparent tardiness cost with setups: the standard textbook index rule."""
    def choose(state):
        w = state["waiting"]
        t, last, setup = state["time"], state["last_family"], state["setup"]
        pbar = sum(j["duration"] for j in w) / len(w)
        flat = [x for row in setup for x in row if x]
        sbar = sum(flat) / len(flat)

        def index(j):
            s = setup[last][j["family"]] if last is not None else 0
            slack = max(0.0, j["due"] - j["duration"] - t)
            return (j["weight"] / j["duration"]) * math.exp(-slack / (k1 * pbar)) * math.exp(-s / (k2 * sbar))
        return max(w, key=index)["id"]
    return choose


ATCS_GRID = [(k1, k2) for k1 in (0.5, 1, 2, 4, 8) for k2 in (0.1, 0.25, 0.5, 1, 2)]

# The workshop's current policy is the textbook rule with its two settings tuned to the world
# on a large set of episodes of its own (never the practice, held-out or verification ones). It defines 0.
TUNE_K1 = (0.5, 0.75, 1, 1.5, 2, 3, 4, 6, 8, 12)
TUNE_K2 = (0.1, 0.15, 0.2, 0.25, 0.32, 0.4, 0.5, 0.65, 0.8, 1, 1.3, 1.6, 2, 2.5, 3.2, 4, 6)
N_TUNE = 150


def _tune_cost(args):
    regime, seed, k1, k2 = args
    policy = atcs(k1, k2)
    return k1, k2, sum(sim.run_episode(make_episode(regime, f"{seed}:tune:{i}"), policy)[0] for i in range(N_TUNE))


def tune_textbook(regime, seed, pool):
    res = pool.map(_tune_cost, [(regime, seed, a, b) for a in TUNE_K1 for b in TUNE_K2])
    k1, k2, _ = min(res, key=lambda r: r[2])
    return [k1, k2]


# ── the clairvoyant: a long search over full orders, knowing every arrival ──

def clairvoyant(args):
    """Best cost found for one episode by simulated annealing over full orders, for `seconds` of CPU."""
    episode, seconds, seed, baseline = args
    rng = random.Random(f"clair:{seed}")
    n = len(episode["jobs"])
    # start from the best textbook schedule, so the result is never worse than any of them
    policies = [sim.edd, wspt] + [atcs(a, b) for a, b in ATCS_GRID] + [atcs(*baseline)]
    cur, order = min((sim.run_episode(episode, p)[:2] for p in policies), key=lambda s: s[0])
    best = cur
    t0 = max(1e-6, 0.02 * cur)
    t_end = t0 / 200.0
    start = time.process_time()
    it, temp = 0, t0
    while True:
        if it % 128 == 0:
            frac = (time.process_time() - start) / seconds
            if frac >= 1.0:
                break
            temp = t0 * (t_end / t0) ** frac
        it += 1
        i = rng.randrange(n)
        k = min(n - 1, max(0, i + rng.randint(-25, 25)))     # jobs only move locally: arrivals bound the order
        if i == k:
            continue
        cand = order[:]
        if rng.random() < 0.6:
            cand.insert(k, cand.pop(i))
        else:
            cand[i], cand[k] = cand[k], cand[i]
        c = sim.order_cost(episode, cand)
        if c <= cur or rng.random() < math.exp((cur - c) / temp):
            order, cur = cand, c
            best = min(best, c)
    return best


def build(seed, ref_seconds=40.0, processes=None):
    """A complete world: the regime, the tuned textbook settings, and every episode
    with the textbook, first-come-first-served and clairvoyant costs the score needs.
    Takes about 25 minutes of a 12-core laptop at the default 40 seconds per episode."""
    regime = make_regime(seed)
    with multiprocessing.Pool(processes or max(1, (os.cpu_count() or 4) - 2)) as pool:
        baseline = tune_textbook(regime, seed, pool)
        base_policy = atcs(*baseline)
        sets, jobs = {"practice": [], "held": [], "verify": []}, []
        for which, case_id, episode_seed in episode_seeds(seed):
            ep = make_episode(regime, episode_seed)
            sets[which].append({"id": case_id, "episode": ep, "base": sim.run_episode(ep, base_policy)[0],
                                "fifo": sim.run_episode(ep, sim.fifo)[0]})
            jobs.append((ep, ref_seconds, f"{seed}:{case_id}", baseline))
        refs = pool.map(clairvoyant, jobs, chunksize=1)
    for case, ref in zip((c for s in sets.values() for c in s), refs):
        case["ref"] = ref
    return {"task": "workshop", "seed": seed, "regime": regime, "baseline": baseline, "sets": sets}
