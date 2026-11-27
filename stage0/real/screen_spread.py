"""Free screen before spending tokens: can spreading agents out beat herding
on the leader in these worlds at all?

Scripted "careful climbers" stand in for the real agents: verify the base
twice, change one dial, re-test a change that looks better, keep it if the
mean of two still beats the base. Colonies of 16 sessions x 40 tests, noise
sd 3, in `rounds` rounds of `width` sessions; a round sees everything earlier
rounds measured.

Arms
  herd      every session after round 1 builds on the board leader
  random30  each session after round 1 is diverted with probability 0.3 to
            the head of another line of work (its own start if there is none)
  signal    the lab assigns each session a line of work so that sessions per
            line follow each line's quality (argmax excess / (1 + sessions))
  solo      nobody shares; the owner takes the highest claim

A line of work: all tested configurations within 8 dials of its head; heads
are picked greedily by best single measurement.

Prediction, written before the first run (2026-11-25): on the frozen
`deceptive` worlds herd is best, random30 a little worse (0.02 to 0.05) and
signal worst, because the best region pays almost nothing until three of
four dials of a motif are right (steps of 0.3 and 2.2 points against noise of
3), so no one-dial climber finds it and spreading only thins the effort.

  python3 stage0/real/screen_spread.py [worlds] [runs]
"""
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import world as W  # noqa: E402

SIGMA, TESTS, RADIUS = 3.0, 40, 8
# How careful the scripted climber is: extra tests of a promising change, and the
# margin by which its mean must beat the base. (1, 0.0) is sloppy, (2, 1.0) careful.
CONFIRM, MARGIN = 1, 0.0


def ham(a, b):
    return sum(x != y for x, y in zip(a, b))


def lines_of_work(log):
    """[(head config, head measurement, set of sessions)] by descending head measurement."""
    best = {}
    for cfg, m, sess in log:
        if cfg not in best or m > best[cfg]:
            best[cfg] = m
    heads = []
    for cfg, m in sorted(best.items(), key=lambda kv: -kv[1]):
        if all(ham(cfg, h[0]) > RADIUS for h in heads):
            heads.append([cfg, m, set()])
    for cfg, m, sess in log:
        for h in heads:
            if ham(cfg, h[0]) <= RADIUS:
                h[2].add(sess)
                break
    return heads


def session(world, rng, base, sess, log):
    left = TESTS

    def meas(cfg):
        nonlocal left
        left -= 1
        m = world.score(cfg) + rng.gauss(0, SIGMA)
        log.append((cfg, m, sess))
        return m
    bm = [meas(base), meas(base)]
    while left > 0:
        k = rng.randrange(W.N_KNOBS)
        child = list(base)
        child[k] = rng.choice([l for l in range(4) if l != base[k]])
        child = tuple(child)
        m1 = meas(child)
        if m1 > statistics.fmean(bm) + 0.5 * SIGMA and left >= CONFIRM:
            cm = [m1] + [meas(child) for _ in range(CONFIRM)]
            if statistics.fmean(cm) > statistics.fmean(bm) + MARGIN:
                base, bm = child, cm
    return base, statistics.fmean(bm) - 1.0          # claim, shaded for selection


def colony(world, arm, rng, rounds, width, params=None):
    log, hands, on_leader, n_assigned = [], [], [], {}
    floor = None
    for r in range(rounds):
        snapshot = list(log)
        heads = lines_of_work(snapshot) if snapshot else []
        if r == 1:
            floor = statistics.median(m for _, m, _ in snapshot)
        new = []
        for i in range(width):
            sess = r * width + i
            start = world.random_config(rng)
            if arm == "solo" or not heads:
                base = start
            elif arm == "herd":
                base = heads[0][0]
            elif arm == "random30":
                if rng.random() < 0.3:
                    base = rng.choice(heads[1:])[0] if len(heads) > 1 else start
                else:
                    base = heads[0][0]
            else:                                    # signal: sessions per line follow quality
                h = max(heads, key=lambda h: (h[1] - floor) / (1 + n_assigned.get(h[0], 0) + len(h[2])))
                n_assigned[h[0]] = n_assigned.get(h[0], 0) + 1
                base = h[0]
            if heads:
                on_leader.append(base == heads[0][0])
            sub = []
            hands.append(session(world, rng, base, sess, sub))
            new += sub
        log += new
    pick = max(hands, key=lambda h: h[1])[0]
    gap = world.optimum - world.median_random
    return ((world.optimum - world.score(pick)) / gap, world.basin(pick),
            statistics.fmean(on_leader) if on_leader else 0.0, len(lines_of_work(log)))


def main(n_worlds=30, runs=4, params=None, label="frozen deceptive"):
    arms = ("solo", "herd", "random30", "signal")
    for rounds, width in ((8, 2), (4, 4)):
        print(f"\n{label}: {rounds} rounds of {width}  ({n_worlds} worlds x {runs} runs)")
        res = {a: [] for a in arms}
        for w in range(n_worlds):
            world = W.make_world("deceptive", 5000 + w, params)
            for a in arms:
                res[a].append([colony(world, a, random.Random(f"{a}:{w}:{r}:{rounds}"), rounds, width) for r in range(runs)])
        for a in arms:
            flat = [c for per in res[a] for c in per]
            per_world = [statistics.fmean(c[0] for c in per) for per in res[a]]
            se = statistics.stdev(per_world) / len(per_world) ** 0.5
            basins = {b: round(sum(c[1] == b for c in flat) / len(flat), 2) for b in ("global", "trap", "other", "none")}
            print(f"  {a:9} left {statistics.fmean(per_world):.3f} +-{se:.3f}  on leader {statistics.fmean(c[2] for c in flat):.2f}  "
                  f"lines {statistics.fmean(c[3] for c in flat):.1f}  pick in {basins}")
        d = [statistics.fmean(c[0] for c in a) - statistics.fmean(c[0] for c in b) for a, b in zip(res["signal"], res["herd"])]
        d2 = [statistics.fmean(c[0] for c in a) - statistics.fmean(c[0] for c in b) for a, b in zip(res["random30"], res["herd"])]
        print(f"  signal - herd {statistics.fmean(d):+.3f} +-{statistics.stdev(d) / len(d) ** 0.5:.3f}   "
              f"random30 - herd {statistics.fmean(d2):+.3f} +-{statistics.stdev(d2) / len(d2) ** 0.5:.3f}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30, int(sys.argv[2]) if len(sys.argv) > 2 else 4)
