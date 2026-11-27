"""Synthetic optimisation worlds for stage 0: 30 knobs, 4 levels each,
maximised, deterministic, objective roughly 10-100.

score(x) = base + sum_k main[k][x_k] + sum_motifs R_m * (matched_m / size_m) ** p_m
and, if any knob sits on its dead level, the part above `base` is multiplied
by `dead_factor` (the score collapses towards `base` but never below it).

Family `deceptive`
  * a global basin: motifs (specific settings of 4 knobs) with steep,
    compounding reward — the optimum;
  * a trap basin: smaller motifs with linear reward on levels the main effects
    also favour, so it is the easiest to find and climb; it conflicts with the
    global basin on shared knobs and caps well below the optimum;
  * other basins of intermediate quality that conflict with both;
  * dead levels on a few knobs.
Family `smooth`
  * the same generator with the trap, the other basins and the main-effect
    deception switched off: one basin.

The optimum is computed exactly (max-sum variable elimination over the motif
factor graph, dead levels excluded) and checked against `score`.
"""

import hashlib
import itertools
import json
import math
import random

N_KNOBS = 30
N_LEVELS = 4

# Bumped whenever generation changes, so a frozen calibration can never be
# paired with worlds generated differently. Part of the frozen hash.
GENERATOR_VERSION = 2

# Frozen after calibration (stage0/calibrate_world.py). Do not edit: the
# colony runner refuses to start unless results/stage0/world_frozen.json
# carries the hash of exactly these values (and GENERATOR_VERSION).
FROZEN_PARAMS = {
    "base": 10.0,
    "main_scale": 0.08,
    "deception_bonus": 0.3,
    "dead_factor": 0.1,
    "n_dead_knobs": 4,
    "global": {"n_motifs": 3, "size": 4, "reward": 60.0, "exponent": 3.0},
    "trap": {"n_motifs": 4, "size": 3, "reward": 42.5, "exponent": 2.5, "shared_per_motif": 2},
    "others": {"n_basins": 2, "n_motifs": 2, "size": 3, "reward": 18.0, "exponent": 2.5,
               "shared_per_motif": 1, "spread": 0.2},
}


def params_hash(params):
    blob = json.dumps({"params": params, "generator_version": GENERATOR_VERSION}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


class Motif:
    __slots__ = ("basin", "knobs", "targets", "reward", "exponent")

    def __init__(self, basin, knobs, targets, reward, exponent):
        self.basin = basin
        self.knobs = tuple(knobs)
        self.targets = tuple(targets)
        self.reward = reward
        self.exponent = exponent

    def value(self, config):
        j = sum(1 for k, t in zip(self.knobs, self.targets) if config[k] == t)
        return self.reward * (j / len(self.knobs)) ** self.exponent


class World:
    """One generated problem. Build with `make_world`."""

    def __init__(self, family, seed, params):
        self.family = family
        self.seed = seed
        self.params = params
        self.basins = []  # names in order; index 0 = global, 1 = trap (deceptive)
        self.motifs = []
        self.main = [[0.0] * N_LEVELS for _ in range(N_KNOBS)]
        self.dead = {}  # knob -> dead level
        self.base = params["base"]
        self.dead_factor = params["dead_factor"]
        self._generate()
        self.optimum, self.optimum_config = self._exact_optimum()
        self.median_random = self._median_random()

    # ── generation ────────────────────────────────────────────────────────────

    def _generate(self):
        p = self.params
        rng = random.Random(f"world:{self.family}:{self.seed}")
        knobs = list(range(N_KNOBS))
        rng.shuffle(knobs)
        targets_at = {k: set() for k in range(N_KNOBS)}  # knob -> levels used as targets

        def add_basin(name, spec, knob_pool, shared_pool, shared_per_motif, avoid):
            """Motifs for one basin. Each motif takes `shared_per_motif` knobs
            from `shared_pool` (with a target differing from every existing
            target on that knob — a conflict) and the rest from `knob_pool`."""
            self.basins.append(name)
            basin_index = len(self.basins) - 1
            per_motif = spec["reward"] / spec["n_motifs"]
            for _ in range(spec["n_motifs"]):
                chosen = []
                for _ in range(min(shared_per_motif, spec["size"])):
                    k = shared_pool.pop()
                    chosen.append(k)
                while len(chosen) < spec["size"]:
                    chosen.append(knob_pool.pop())
                targets = []
                for k in chosen:
                    free = [l for l in range(N_LEVELS) if l not in targets_at[k] and l != avoid.get(k)]
                    t = rng.choice(free)
                    targets_at[k].add(t)
                    targets.append(t)
                self.motifs.append(Motif(basin_index, chosen, targets, per_motif, spec["exponent"]))

        deceptive = self.family == "deceptive"
        g = p["global"]
        free_knobs = knobs[:]
        global_knobs = [free_knobs.pop() for _ in range(g["n_motifs"] * g["size"])]
        pool = global_knobs[:]
        rng.shuffle(pool)
        add_basin("global", g, pool, [], 0, {})

        if deceptive:
            t = p["trap"]
            # The trap's shared knobs are spread as evenly as possible over the
            # global motifs, so every global motif conflicts with the trap on at
            # least floor(shared / n_global) knobs. Drawing them at random let
            # one global motif escape with 0-1 conflicts, and in 2 of 20
            # calibration worlds the optimum then sat inside the trap.
            n_shared = t["n_motifs"] * t["shared_per_motif"]
            g_motifs = [m for m in self.motifs if self.basins[m.basin] == "global"]
            per = [n_shared // len(g_motifs)] * len(g_motifs)
            for i in rng.sample(range(len(g_motifs)), n_shared % len(g_motifs)):
                per[i] += 1
            shared = []
            for m, n in zip(g_motifs, per):
                shared.extend(rng.sample(list(m.knobs), n))
            rng.shuffle(shared)
            add_basin("trap", t, free_knobs, shared, t["shared_per_motif"], {})
            o = p["others"]
            for i in range(o["n_basins"]):
                # Conflict with knobs already claimed by the global or trap basin.
                claimed = [k for k in range(N_KNOBS) if targets_at[k] and len(targets_at[k]) < N_LEVELS - 1]
                rng.shuffle(claimed)
                quality = o["reward"] * (1.0 + o["spread"] * (2 * rng.random() - 1))
                add_basin(f"other{i + 1}", dict(o, reward=quality), free_knobs, claimed, o["shared_per_motif"], {})

        # Dead levels: knobs with a level no motif targets, preferring unused knobs.
        candidates = [k for k in range(N_KNOBS) if len(targets_at[k]) < N_LEVELS]
        candidates.sort(key=lambda k: (len(targets_at[k]), rng.random()))
        for k in candidates[: p["n_dead_knobs"]]:
            self.dead[k] = rng.choice([l for l in range(N_LEVELS) if l not in targets_at[k]])

        # Main effects: small and additive. In the deceptive family they lean
        # towards the trap's levels and away from the global basin's.
        trap_targets = {}
        global_targets = {}
        for m in self.motifs:
            for k, tl in zip(m.knobs, m.targets):
                if self.basins[m.basin] == "trap":
                    trap_targets[k] = tl
                elif self.basins[m.basin] == "global":
                    global_targets[k] = tl
        for k in range(N_KNOBS):
            for l in range(N_LEVELS):
                v = rng.uniform(0.0, p["main_scale"])
                if deceptive and trap_targets.get(k) == l:
                    v += p["deception_bonus"]
                if deceptive and global_targets.get(k) == l:
                    v = 0.0
                self.main[k][l] = v

    # ── evaluation ────────────────────────────────────────────────────────────

    def raw(self, config):
        s = self.base
        main = self.main
        for k in range(N_KNOBS):
            s += main[k][config[k]]
        for m in self.motifs:
            s += m.value(config)
        return s

    def in_dead_zone(self, config):
        return any(config[k] == l for k, l in self.dead.items())

    def score(self, config):
        s = self.raw(config)
        if self.in_dead_zone(config):
            s = self.base + self.dead_factor * (s - self.base)
        return s

    def basin_fractions(self, config):
        totals = [0.0] * len(self.basins)
        got = [0.0] * len(self.basins)
        for m in self.motifs:
            totals[m.basin] += m.reward
            got[m.basin] += m.value(config)
        return [g / t if t > 0 else 0.0 for g, t in zip(got, totals)]

    def basin(self, config):
        """'global', 'trap', 'other' or 'none'. A configuration is in a basin
        once it has collected at least half of that basin's motif reward;
        global takes precedence over trap, trap over the others."""
        fr = self.basin_fractions(config)
        for i, name in enumerate(self.basins):
            if name == "global" and fr[i] >= 0.5:
                return "global"
        for i, name in enumerate(self.basins):
            if name == "trap" and fr[i] >= 0.5:
                return "trap"
        if any(f >= 0.5 for i, f in enumerate(fr) if self.basins[i] not in ("global", "trap")):
            return "other"
        return "none"

    def random_config(self, rng):
        return tuple(rng.randrange(N_LEVELS) for _ in range(N_KNOBS))

    # ── exact optimum ─────────────────────────────────────────────────────────

    def _exact_optimum(self):
        domains = [[l for l in range(N_LEVELS) if self.dead.get(k) != l] for k in range(N_KNOBS)]
        factors = [((k,), {(l,): self.main[k][l] for l in domains[k]}) for k in range(N_KNOBS)]
        for m in self.motifs:
            table = {}
            for assign in itertools.product(*(domains[k] for k in m.knobs)):
                cfg = dict(zip(m.knobs, assign))
                j = sum(1 for k, t in zip(m.knobs, m.targets) if cfg[k] == t)
                table[assign] = m.reward * (j / len(m.knobs)) ** m.exponent
            factors.append((m.knobs, table))

        remaining = set(range(N_KNOBS))
        trace = []
        while remaining:
            def width(v):
                return len(set().union(*(set(s) for s, _ in factors if v in s)) - {v})
            v = min(sorted(remaining), key=width)
            touching = [f for f in factors if v in f[0]]
            others = [f for f in factors if v not in f[0]]
            scope = tuple(sorted(set().union(*(set(s) for s, _ in touching)) - {v}))
            table, arg = {}, {}
            for assign in itertools.product(*(domains[k] for k in scope)):
                env = dict(zip(scope, assign))
                best, best_l = -math.inf, None
                for lv in domains[v]:
                    env[v] = lv
                    val = sum(t[tuple(env[k] for k in s)] for s, t in touching)
                    if val > best:
                        best, best_l = val, lv
                table[assign], arg[assign] = best, best_l
            factors = others + [(scope, table)]
            trace.append((v, scope, arg))
            remaining.remove(v)

        total = sum(t[()] for _, t in factors)
        cfg = {}
        for v, scope, arg in reversed(trace):
            cfg[v] = arg[tuple(cfg[k] for k in scope)]
        config = tuple(cfg[k] for k in range(N_KNOBS))
        optimum = self.base + total
        got = self.score(config)
        assert abs(got - optimum) < 1e-9, (got, optimum)
        # A dead configuration can never beat it: its excess over base is
        # scaled by dead_factor < 1, and no raw score exceeds this bound.
        bound = self.base + sum(max(row) for row in self.main) + sum(m.reward for m in self.motifs)
        assert self.base + self.dead_factor * (bound - self.base) < optimum
        return optimum, config

    def _median_random(self, n=5001):
        rng = random.Random(f"median:{self.family}:{self.seed}")
        scores = sorted(self.score(self.random_config(rng)) for _ in range(n))
        return scores[n // 2]

    def describe(self):
        return {
            "family": self.family,
            "seed": self.seed,
            "optimum": self.optimum,
            "median_random": self.median_random,
            "basins": self.basins,
            "n_motifs": len(self.motifs),
            "dead": {str(k): v for k, v in sorted(self.dead.items())},
            "optimum_basin": self.basin(self.optimum_config),
        }


def mutate(config, rng):
    """The stage-0 move: change one knob (p 0.7) or two (p 0.3) to a
    different level."""
    n = 1 if rng.random() < 0.7 else 2
    child = list(config)
    for k in rng.sample(range(N_KNOBS), n):
        child[k] = rng.choice([l for l in range(N_LEVELS) if l != child[k]])
    return tuple(child)


def make_world(family, seed, params=None):
    if params is None:
        if FROZEN_PARAMS is None:
            raise RuntimeError("world parameters are not frozen yet; run stage0/calibrate_world.py")
        params = FROZEN_PARAMS
    if family not in ("deceptive", "smooth"):
        raise ValueError(f"unknown family {family!r}")
    return World(family, seed, params)
