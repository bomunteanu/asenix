"""Toy hub: a fast, pure-Python stand-in for the stage-0 hub, for screening ideas.

It keeps the stage-0 worlds (stage0/world.py), the stage-0 ants (16 per round,
`mixed` choice rule, one- or two-knob changes, negative result when more than
5% below the parent) and the replicated embedding geometry (stage0/encoding.py),
and lets the survey rule, the amount of noise and the colony size vary.

Exploratory by design: nothing shown here replaces a run on the real hub. The
earlier validation of this approach against the hub's primary batch is in
screen_tune_vs_redesign.py.

A regime is a dict:
  rank     how the hub estimates each result's quality:
             "obs"     the published (possibly noisy) score
             "true"    the noise-free score (an oracle, for reference only)
             "shrink"  mean of all evaluations of that configuration, shrunk
                       towards the corpus mean (one prior pseudo-observation)
             "field"   distance-weighted mean of published scores within the
                       neighbourhood radius (a trail that pools nearby evidence)
  show     how the survey picks 10 results:
             "random"  uniformly
             "top"     the 10 best by the estimate (a leaderboard)
             "soft"    sampled, weight exp(-rank/tau) / (1 + claims) [/ (1 + uses)]
  tau      spread of "soft"
  use_penalty  divide "soft" weights by (1 + times already built on)
  replicate    probability that an ant re-evaluates its chosen parent instead of
               changing it, when that configuration has been evaluated only once
"""
import math
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import encoding as E  # noqa: E402
import world as W  # noqa: E402

LIMIT = 10
EARLY_ROUND = 8

# ── geometry, replicated from the hub's structured encoder ───────────────────
_LV = [[E.categorical_vector(k, t) for t in E.LEVEL_TOKENS[k]] for k in E.KNOB_NAMES]
_KD = [[[sum(a * b for a, b in zip(_LV[k][i], _LV[k][j])) for j in range(4)] for i in range(4)] for k in range(30)]
_TV = {"finding": E.atom_type_vector("Finding"), "negative_result": E.atom_type_vector("NegativeResult")}
_TT = {(a, b): sum(x * y for x, y in zip(_TV[a], _TV[b])) for a in _TV for b in _TV}
_SELF = sum(_KD[k][0][0] for k in range(30))


def distance(ca, ta, cb, tb):
    num = 1.0 + _TT[(ta, tb)] + sum(_KD[k][ca[k]][cb[k]] for k in range(30))
    return 1.0 - num / math.sqrt((1.0 + _TT[(ta, ta)] + _SELF) * (1.0 + _TT[(tb, tb)] + _SELF))


def sample_without_replacement(weights, k, rng):
    idx = list(range(len(weights)))
    w = list(weights)
    out = []
    while len(out) < k and idx:
        r = rng.random() * sum(w)
        c, pick = 0.0, len(idx) - 1
        for p, x in enumerate(w):
            c += x
            if r < c:
                pick = p
                break
        out.append(idx.pop(pick))
        w.pop(pick)
    return out


class Corpus:
    """Everything published in one project, plus the hub's quality estimate."""

    def __init__(self, regime):
        self.regime = regime
        self.cfg, self.typ, self.obs, self.true = [], [], [], []
        self.uses, self.claims = [], {}
        self.by_cfg = {}            # config -> [sum of observations, count]
        self.geom = regime.get("rank") == "field"
        self.D, self.radius, self.last_cal = [], 0.75, 0
        self.est, self.order = [], []

    def add(self, cfg, typ, obs, true, parent):
        if self.geom:
            d = [distance(cfg, typ, self.cfg[j], self.typ[j]) for j in range(len(self.cfg))]
            for j, x in enumerate(d):
                self.D[j].append(x)
            self.D.append(d + [0.0])
        self.cfg.append(cfg); self.typ.append(typ); self.obs.append(obs); self.true.append(true)
        self.uses.append(0)
        rec = self.by_cfg.setdefault(cfg, [0.0, 0])
        rec[0] += obs; rec[1] += 1
        if parent is not None:
            self.uses[parent] += 1

    def _calibrate(self, k=5):
        n = len(self.cfg)
        if n < 10 or (self.last_cal and n < 1.25 * self.last_cal):
            return
        kd = sorted(sorted(self.D[i][j] for j in range(n) if j != i)[k - 1] for i in range(n))
        self.radius = min(1.0, max(0.001, (kd[(n - 1) // 2] + kd[n // 2]) / 2.0))
        self.last_cal = n

    def refresh(self):
        """Recompute estimates and the ranking. Called once per round: nothing
        is published inside a round, so the ranking cannot change within one."""
        n = len(self.cfg)
        kind = self.regime.get("rank", "obs")
        if kind == "obs":
            self.est = list(self.obs)
        elif kind == "true":
            self.est = list(self.true)
        elif kind == "shrink":
            mu = statistics.fmean(self.obs) if n else 0.0
            self.est = [(self.by_cfg[c][0] + mu) / (self.by_cfg[c][1] + 1.0) for c in self.cfg]
        elif kind == "field":
            self._calibrate()
            r = self.radius
            self.est = []
            for i in range(n):
                num, den = self.obs[i], 1.0
                row = self.D[i]
                for j in range(n):
                    if j != i and row[j] < r:
                        w = 1.0 - row[j] / r
                        num += w * self.obs[j]; den += w
                self.est.append(num / den)
        order = sorted(range(n), key=lambda i: (-self.est[i], -i))
        if kind == "shrink":            # one entry per configuration
            seen, dedup = set(), []
            for i in order:
                if self.cfg[i] not in seen:
                    seen.add(self.cfg[i]); dedup.append(i)
            order = dedup
        self.order = order
        self.claims = {}

    def survey(self, rng):
        n = len(self.order)
        if n == 0:
            return []
        show = self.regime["show"]
        if show == "random":
            return rng.sample(range(len(self.cfg)), min(LIMIT, len(self.cfg)))
        if show == "top":
            return self.order[:LIMIT]
        tau = self.regime.get("tau", 3.0)
        cand = self.order[: max(200, int(40 * tau))]     # weights beyond this are negligible
        use = self.regime.get("use_penalty", False)
        w = [math.exp(-pos / tau) / (1 + self.claims.get(i, 0)) / ((1 + self.uses[i]) if use else 1.0)
             for pos, i in enumerate(cand)]
        return [cand[p] for p in sample_without_replacement(w, LIMIT, rng)]

    def recommend(self):
        """The result this regime would hand to its owner as the best one."""
        return self.order[0]


def run_colony(regime, family, world_seed, run_seed, ants=16, rounds=25, sigma=0.0):
    world = W.make_world(family, world_seed)
    corpus = Corpus(regime)
    rng_hub = random.Random(f"hub:{sorted(regime.items())}:{world_seed}:{run_seed}")
    rho = regime.get("replicate", 0.0)
    n_eval = {}
    rel, parents, best_true, replications, early = [], set(), -1.0, 0, None
    for rnd in range(1, rounds + 1):
        corpus.refresh()
        plans = []
        for ant in range(ants):
            rng = random.Random(f"ant:{run_seed}:{rnd}:{ant}")    # the same ants in every regime
            sug = corpus.survey(rng_hub)
            if not sug:
                plans.append((None, world.random_config(rng)))
                continue
            b = max(range(len(sug)), key=lambda i: (corpus.est[sug[i]], -i))
            p = sug[b] if rng.random() < 0.7 else sug[rng.randrange(len(sug))]
            corpus.claims[p] = corpus.claims.get(p, 0) + 1
            parents.add(p)
            if best_true > 0:
                rel.append(corpus.true[p] / best_true)
            if rho and corpus.by_cfg[corpus.cfg[p]][1] < 2 and rng.random() < rho:
                plans.append((p, corpus.cfg[p])); replications += 1
            else:
                plans.append((p, W.mutate(corpus.cfg[p], rng)))
        for p, child in plans:
            true = world.score(child)
            k = n_eval.get(child, 0); n_eval[child] = k + 1
            obs = true + (random.Random(f"noise:{world_seed}:{run_seed}:{child}:{k}").gauss(0.0, sigma) if sigma else 0.0)
            worse = p is not None and obs < 0.95 * corpus.est[p]
            corpus.add(child, "negative_result" if worse else "finding", obs, true, p)
        best_true = max(corpus.true)
        if rnd == EARLY_ROUND:
            early = best_true
    corpus.refresh()
    gap = world.optimum - world.median_random
    total = len(corpus.cfg)
    return {
        "world": world_seed, "seed": run_seed,
        "found": (world.optimum - best_true) / gap,                          # best result evaluated
        "early": (world.optimum - (early if early is not None else best_true)) / gap,
        "picked": (world.optimum - corpus.true[corpus.recommend()]) / gap,   # the result it would hand over
        "parent_rel": statistics.fmean(rel) if rel else float("nan"),
        "parents": len(parents), "dup": 1 - len(corpus.by_cfg) / total,
        "replications": replications / total,
    }


def bootstrap_ci(pairs, n=4000):
    """pairs: (world, difference). Resamples worlds."""
    by = {}
    for w, d in pairs:
        by.setdefault(w, []).append(d)
    ws, rng, ms = sorted(by), random.Random(0), []
    for _ in range(n):
        ms.append(statistics.fmean(d for w in (rng.choice(ws) for _ in ws) for d in by[w]))
    ms.sort()
    return ms[int(0.025 * n)], ms[int(0.975 * n) - 1]


def _job(a):
    name, regime, kw = a
    out = run_colony(regime, **kw)
    out["name"] = name
    return out


def compare(pool, title, regimes, worlds, seeds, reference, metric="picked", family="deceptive", **kw):
    """Run every regime on the same worlds and seeds; print means and paired
    differences from `reference` with a bootstrap interval over worlds."""
    jobs = [(name, reg, dict(family=family, world_seed=w, run_seed=s, **kw))
            for name, reg in regimes.items() for w in worlds for s in seeds]
    res = pool.map(_job, jobs, chunksize=2)
    by = {}
    for r in res:
        by.setdefault(r["name"], {})[(r["world"], r["seed"])] = r
    print(f"\n{title}  ({len(worlds)} worlds x {len(seeds)} seeds)")
    print(f"  {'regime':30s} {'handed over':>11s} {'vs ' + reference:>30s} {'best seen':>9s} {'parent/best':>11s} {'parents':>7s} {'dup':>5s} {'repl':>5s}")
    rows = {}
    for name in regimes:
        rs = by[name]
        f = lambda k: statistics.fmean(v[k] for v in rs.values())  # noqa: E731
        ci = ""
        if name != reference:
            pairs = [(k[0], rs[k][metric] - by[reference][k][metric]) for k in rs]
            ci = "{:+.3f} [{:+.3f}, {:+.3f}]".format(statistics.fmean(d for _, d in pairs), *bootstrap_ci(pairs))
        print(f"  {name:30s} {f('picked'):11.3f} {ci:>30s} {f('found'):9.3f} {f('parent_rel'):11.2f} {f('parents'):7.0f} {f('dup'):5.2f} {f('replications'):5.2f}")
        rows[name] = {"picked": f("picked"), "found": f("found"), "vs_reference": ci}
    return rows
