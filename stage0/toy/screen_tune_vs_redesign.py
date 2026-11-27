#!/usr/bin/env python3
"""Offline screen: can tuning rescue the current score, and would a quality-based score do better?

Pure Python, no hub. It re-implements (a) the stage-0 ants exactly as run_colony.py runs them and
(b) the repaired hub's pheromone mechanism, using the replicated embedding geometry from
stage0/encoding.py. Step 1 validates the emulation against the real hub's primary batch; only if
that matches are the sweeps worth reading. Exploratory: nothing here replaces a run on the hub.
"""
import math, random, statistics, sys, os, json, itertools
from multiprocessing import Pool

WT = "/Users/bogdanmunteanu/Desktop/Projects/asenix/.claude/worktrees/stage0-sim"
sys.path.insert(0, os.path.join(WT, "stage0"))
import world as W, encoding as E

ANTS, ROUNDS, LIMIT = 16, 25, 10
# ── geometry, replicated ────────────────────────────────────────────────────
LV = [[E.categorical_vector(k, t) for t in E.LEVEL_TOKENS[k]] for k in E.KNOB_NAMES]
KD = [[[sum(a * b for a, b in zip(LV[k][i], LV[k][j])) for j in range(4)] for i in range(4)] for k in range(30)]
TV = {"finding": E.atom_type_vector("Finding"), "negative_result": E.atom_type_vector("NegativeResult")}
TT = {(a, b): sum(x * y for x, y in zip(TV[a], TV[b])) for a in TV for b in TV}
SELF = sum(KD[k][0][0] for k in range(30))


def dist(ca, ta, cb, tb):
    num = 1.0 + TT[(ta, tb)] + sum(KD[k][ca[k]][cb[k]] for k in range(30))
    return 1.0 - num / math.sqrt((1.0 + TT[(ta, ta)] + SELF) * (1.0 + TT[(tb, tb)] + SELF))


def softmax_log(scores, T):
    logs = [math.log(s) for s in scores]
    mu = statistics.fmean(logs); sd = statistics.pstdev(logs)
    if sd < 1e-9:
        return [1.0] * len(scores)
    return [math.exp((l - mu) / sd / T) for l in logs]


def sample_wo(weights, k, rng):
    idx = list(range(len(weights))); w = list(weights); out = []
    while len(out) < k and idx:
        tot = sum(w); r = rng.random() * tot; c = 0.0; pick = len(idx) - 1
        for p, x in enumerate(w):
            c += x
            if r < c:
                pick = p; break
        out.append(idx.pop(pick)); w.pop(pick)
    return out


class Hub:
    """The repaired hub's pheromone state for one project."""
    def __init__(self, eps=0.05, half_life=50.0, k=5, geom=True):
        self.geom = geom
        self.eps, self.f, self.k = eps, 2 ** (-1.0 / half_life), k
        self.cfg, self.typ, self.obj = [], [], []
        self.att, self.rep, self.cnt, self.claims = [], [], [], []
        self.kids, self.fails, self.parent = [], [], []
        self.D = []
        self.radius, self.last_cal = 0.75, 0

    def _recalibrate(self):
        n = len(self.cfg)
        if n < 10 or (self.last_cal and n < 1.25 * self.last_cal):
            return
        kd = sorted(sorted(self.D[i][j] for j in range(n) if j != i)[self.k - 1] for i in range(n))
        m = (kd[(n - 1) // 2] + kd[n // 2]) / 2.0
        r = min(1.0, max(0.001, m)); self.last_cal = n
        if abs(r - self.radius) > 1e-12:
            self.radius = r
            self.cnt = [sum(1 for j in range(n) if j != i and self.D[i][j] < r) for i in range(n)]

    def publish(self, cfg, typ, obj, parent):
        if not self.geom:
            self.cfg.append(cfg); self.typ.append(typ); self.obj.append(obj); self.claims.append(0)
            self.att.append(0.0); self.rep.append(0.0); self.cnt.append(0)
            self.kids.append(0); self.fails.append(0); self.parent.append(parent)
            if parent is not None:
                self.kids[parent] += 1
                if typ != 'finding':
                    self.fails[parent] += 1
            return
        self._recalibrate()
        n = len(self.cfg)
        d = [dist(cfg, typ, self.cfg[j], self.typ[j]) for j in range(n)]
        for j in range(n):
            self.D[j].append(d[j])
            a = self.att[j] * self.f
            self.att[j] = a if a >= 0.001 else 0.0
        self.D.append(d + [0.0])
        nb = [j for j in range(n) if d[j] < self.radius]
        for j in nb:
            self.cnt[j] += 1
        att, rep = 0.0, 0.0
        if typ == "finding":
            if nb:
                best = max(self.obj[j] for j in nb)
                boost = min(100.0, (obj - best) / abs(best)) if obj > best else 0.0
                if boost > 0:
                    for j in nb:
                        self.att[j] += boost
                att = sum(self.att[j] for j in nb) / len(nb)
        else:
            rep = 1.0
            for j in nb:
                p = (1.0 - d[j]) * 0.5
                if p > 0.05:
                    self.rep[j] = min(10.0, self.rep[j] + p)
        self.cfg.append(cfg); self.typ.append(typ); self.obj.append(obj)
        self.att.append(att); self.rep.append(rep); self.cnt.append(len(nb)); self.claims.append(0)
        self.kids.append(0); self.fails.append(0); self.parent.append(parent)
        if parent is not None:
            self.kids[parent] += 1
            if typ != "finding":
                self.fails[parent] += 1

    def v1_scores(self):
        return [(1.0 / (1 + self.cnt[i])) * (self.att[i] + self.eps) / (1 + self.rep[i]) / (1 + self.claims[i])
                for i in range(len(self.cfg))]

    def ranks(self):
        order = sorted(range(len(self.obj)), key=lambda i: (-self.obj[i], -i))
        r = [0] * len(order)
        for pos, i in enumerate(order):
            r[i] = pos
        return order, r


def survey(hub, arm, rng):
    n = len(hub.cfg)
    if n == 0:
        return []
    kind = arm[0]
    if kind == "random":
        return rng.sample(range(n), min(LIMIT, n))
    if kind == "leaderboard":
        return hub.ranks()[0][:LIMIT]
    if kind == "v1":                      # current formula; arm = ("v1", eps, half_life, T)
        return sample_wo(softmax_log(hub.v1_scores(), arm[3]), LIMIT, rng)
    # quality-based: arm = (kind, tau)
    _, r = hub.ranks(); tau = arm[1]
    w = []
    for i in range(n):
        x = math.exp(-r[i] / tau) / (1 + hub.claims[i])
        if kind == "qx":                  # exhaustion: failed attempts to build on it
            x /= (1 + hub.fails[i])
        elif kind == "qu":                # use count: every attempt to build on it
            x /= (1 + hub.kids[i])
        elif kind == "qn":                # plus a novelty bonus, additive
            x += arm[2] * (1.0 / (1 + hub.cnt[i])) / n
        w.append(x)
    return sample_wo(w, LIMIT, rng)


def run(args):
    arm, wseed, rseed, family = args[:4]
    ANTS, ROUNDS = (args[4], args[5]) if len(args) > 4 else (16, 25)
    world = W.make_world(family, wseed)
    hub = Hub(*(arm[1:3] if arm[0] == "v1" else ()), geom=arm[0] in ("v1", "qn"))
    rng_hub = random.Random(f"hub:{arm}:{wseed}:{rseed}")
    best, rel, parents = -1.0, [], set()
    for rnd in range(1, ROUNDS + 1):
        plans = []
        for ant in range(ANTS):
            rng = random.Random(f"ant:{rseed}:{rnd}:{ant}")     # identical across arms
            sug = survey(hub, arm, rng_hub)
            if not sug:
                plans.append((None, world.random_config(rng)))
                continue
            b = max(range(len(sug)), key=lambda i: (hub.obj[sug[i]], -i))
            p = sug[b] if rng.random() < 0.7 else sug[rng.randrange(len(sug))]
            hub.claims[p] += 1
            plans.append((p, W.mutate(hub.cfg[p], rng)))
            rel.append(hub.obj[p] / best); parents.add(p)
        for p, child in plans:
            s = world.score(child)
            typ = "negative_result" if (p is not None and s < 0.95 * hub.obj[p]) else "finding"
            hub.publish(child, typ, s, p)
        hub.claims = [0] * len(hub.cfg)
        best = max(hub.obj)
    gap = world.optimum - world.median_random
    sc = hub.v1_scores()
    # rank correlation of the v1 score with quality at the end (only meaningful for v1 arms)
    def rk(xs):
        o = sorted(range(len(xs)), key=lambda i: xs[i]); r = [0] * len(xs)
        for pos, i in enumerate(o): r[i] = pos
        return r
    ra, rb = rk(sc), rk(hub.obj); ma = (len(ra) - 1) / 2
    rho = sum((x - ma) * (y - ma) for x, y in zip(ra, rb)) / sum((x - ma) ** 2 for x in ra)
    return dict(arm=arm, world=wseed, seed=rseed, regret=(world.optimum - best) / gap,
                parent_rel=statistics.fmean(rel), parents=len(parents),
                nbr_median=statistics.median(hub.cnt), rho=rho,
                dup=1 - len(set(hub.cfg)) / len(hub.cfg))


def boot(pairs, n=4000):
    by = {}
    for w, d in pairs: by.setdefault(w, []).append(d)
    ws = sorted(by); rng = random.Random(0); ms = []
    for _ in range(n):
        ms.append(statistics.fmean(d for w in (rng.choice(ws) for _ in ws) for d in by[w]))
    ms.sort()
    return ms[int(0.025 * n)], ms[int(0.975 * n) - 1]


def table(pool, title, arms, worlds, seeds, ref=("leaderboard",), family="deceptive", ants=16, rounds=25):
    jobs = [(a, w, s, family, ants, rounds) for a in arms for w in worlds for s in seeds]
    res = pool.map(run, jobs, chunksize=4)
    by = {}
    for r in res: by.setdefault(r["arm"], {})[(r["world"], r["seed"])] = r
    print(f"\n{title}  ({len(worlds)} worlds x {len(seeds)} seeds)")
    print(f"  {'arm':34s} {'regret':>7s} {'vs ' + ref[0]:>26s} {'parent/best':>11s} {'parents':>7s} {'dup':>5s}")
    out = {}
    for a in arms:
        rs = by[a]; m = statistics.fmean(v["regret"] for v in rs.values())
        pairs = [(k[0], rs[k]["regret"] - by[ref][k]["regret"]) for k in rs] if ref in by and a != ref else None
        ci = "" if not pairs else "{:+.3f} [{:+.3f}, {:+.3f}]".format(statistics.fmean(d for _, d in pairs), *boot(pairs))
        extra = f"  rho {statistics.fmean(v['rho'] for v in rs.values()):+.2f} nbrs {statistics.median(v['nbr_median'] for v in rs.values()):.0f}" if a[0] == "v1" else ""
        print(f"  {str(a):34s} {m:7.3f} {ci:>26s} {statistics.fmean(v['parent_rel'] for v in rs.values()):11.2f} {statistics.fmean(v['parents'] for v in rs.values()):7.0f} {statistics.fmean(v['dup'] for v in rs.values()):5.2f}{extra}")
        out[a] = m
    return out


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "scale":
    R, L = ("random",), ("leaderboard",)
    with Pool(10) as pool:
        for ants, rounds in ((16, 100), (64, 25), (256, 6)):
            table(pool, f"6. SCALE at a fixed budget of ~1600 evaluations: {ants} ants x {rounds} rounds (deceptive, fresh worlds)",
                  [R, L, ("q", 3.0), ("q", 10.0), ("qu", 3.0), ("qu", 10.0)], range(4000, 4010), [1, 2, 3], ants=ants, rounds=rounds)
elif __name__ == "__main__":
    R, L, V1 = ("random",), ("leaderboard",), ("v1", 0.05, 50.0, 1.0)
    with Pool(10) as pool:
        table(pool, "1. VALIDATION against the hub's primary batch (hub: random 0.440, leaderboard 0.174, pheromone 0.424; parent/best 0.79, 0.98, 0.77; rho -0.19)",
              [R, L, V1], range(100, 110), [1, 2, 3])
        tune_w, seeds = range(2000, 2010), [1, 2, 3]
        grid = [("v1", e, h, t) for e in (0.05, 0.01, 0.001) for h in (50.0, 200.0, 1000.0) for t in (1.0, 0.5, 0.25)]
        t = table(pool, "2. TUNING the current formula (eps, half-life, T) on tuning worlds", [R, L] + grid, tune_w, seeds)
        best_v1 = min(grid, key=lambda a: t[a])
        cands = [(k, tau) for k in ("q", "qx", "qu") for tau in (3.0, 10.0, 30.0)] + [("qn", 10.0, 1.0), ("qn", 10.0, 5.0)]
        c = table(pool, "3. QUALITY-BASED scores on the same tuning worlds", [R, L] + cands, tune_w, seeds)
        best_q = min(cands, key=lambda a: c[a])
        print("\nbest tuned v1:", best_v1, "| best quality-based:", best_q)
        table(pool, "4. HELD-OUT check of the two winners on fresh worlds (deceptive)", [R, L, V1, best_v1, best_q], range(3000, 3020), seeds)
        table(pool, "5. Same on fresh SMOOTH worlds", [R, L, V1, best_v1, best_q], range(3000, 3010), seeds, family="smooth")
