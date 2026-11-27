"""Free screen: is a board the hub vouches for worth more than a raw scoreboard,
and does that depend on how noisy a single test is?

Scripted careful climbers, colonies of `rounds` x 2 sessions x 40 tests.

  plain    the board shows the best single measurement of each configuration.
           A session re-tests the top three once each, takes the best, tests it
           once more, then climbs.
  pooled   the hub averages every measurement anyone made of a configuration
           and ranks by the low end of mean +- 2 standard errors. A session
           takes the top entry and, if it rests on 3 or more tests, trusts the
           average and climbs straight away.

Prediction, written before the first run (2026-11-25): at noise sd 3 pooled is
a little better (0.02 to 0.05), too small to see with four puzzles. At noise
sd 6 the raw board's leader is usually a fluke, and pooled is better by 0.10
or more after 12 sessions.

Outcome (same day): the prediction was wrong. With 40 tests per session,
"trust the top" was worse than the raw board at every noise level (0.04 to
0.12 by 16 to 32 sessions), whatever the caution of the ranking, because the
colony stops giving fresh unconfirmed results a second look. Giving pooled
sessions the same try-the-top-three habit (`pooled_try3`) made it equal to the
raw board. Pooling pays only when sessions are many and short: at 5 tests x 64
sessions the gap is 0.10 to 0.19 in pooled's favour. A four-puzzle paid run of
that size would call it clear about 30 to 60% of the time.

  python3 stage0/real/screen_pooled.py [worlds] [runs]
"""
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import world as W  # noqa: E402

TESTS = 40
# How the pooled board ranks: average minus CAUTION standard errors, among
# configurations tested at least MIN_N times. The first version used (2, 1).
CAUTION, MIN_N = 2.0, 1


def session(world, rng, sigma, base, prior, log):
    left = TESTS

    def meas(cfg):
        nonlocal left
        left -= 1
        m = world.score(cfg) + rng.gauss(0, sigma)
        log.append((cfg, m))
        return m
    bm = list(prior)
    while len(bm) < 2:
        bm.append(meas(base))
    while left > 0:
        k = rng.randrange(W.N_KNOBS)
        child = list(base)
        child[k] = rng.choice([l for l in range(4) if l != base[k]])
        child = tuple(child)
        m1 = meas(child)
        if m1 > statistics.fmean(bm) + 0.5 * sigma and left >= 2:
            cm = [m1, meas(child), meas(child)]
            if statistics.fmean(cm) > statistics.fmean(bm) + sigma / 3:
                base, bm = child, cm
    return base, statistics.fmean(bm) - sigma / 3


def colony(world, arm, rng, rounds, sigma, width=2):
    log, hands, spent_checking = [], [], []
    gap = world.optimum - world.median_random
    for r in range(rounds):
        by = {}
        for cfg, m in log:
            by.setdefault(cfg, []).append(m)
        new = []
        for i in range(width):
            sub, prior = [], []
            if not by:
                base = world.random_config(rng)
            elif arm == "plain":
                top = sorted(by, key=lambda c: -max(by[c]))[:3]
                own = {}
                for c in top:
                    m = world.score(c) + rng.gauss(0, sigma)
                    sub.append((c, m))
                    own[c] = m
                base = max(top, key=lambda c: (max(by[c]) + own[c]) / 2)
                prior = [own[base]]
            elif arm == "pooled_try3":
                # Same habit as the plain session (try the three most promising, keep the best),
                # but "promising" and "best" use every measurement on record.
                top = sorted(by, key=lambda c: -(statistics.fmean(by[c]) + sigma / len(by[c]) ** 0.5))[:3]
                own = {}
                for c in top:
                    m = world.score(c) + rng.gauss(0, sigma)
                    sub.append((c, m))
                    own[c] = m
                base = max(top, key=lambda c: statistics.fmean(by[c] + [own[c]]))
                prior = by[base] + [own[base]]
            else:
                ok = [c for c in by if len(by[c]) >= MIN_N] or list(by)
                base = max(ok, key=lambda c: statistics.fmean(by[c]) - CAUTION * sigma / len(by[c]) ** 0.5)
                prior = list(by[base]) if len(by[base]) >= 3 else []
            n_before = len(sub)
            # the checking tests already made come out of this session's 40
            global TESTS
            keep = TESTS
            TESTS = keep - n_before
            cfg, claim = session(world, rng, sigma, base, prior, sub)
            TESTS = keep
            spent_checking.append(n_before + (2 - len(prior) if len(prior) < 2 else 0) if by else 0)
            hands.append((cfg, claim))
            new += sub
        log += new
    pick = max(hands, key=lambda h: h[1])[0]
    return (world.optimum - world.score(pick)) / gap, statistics.fmean(spent_checking)


def main(n_worlds=30, runs=4):
    worlds = [W.make_world("deceptive", 5000 + w) for w in range(n_worlds)]
    print("distance left to the optimum (lower is better); +- standard error over worlds; 'checking' = tests per session spent re-testing the base")
    for sigma in (3.0, 6.0, 9.0):
        for rounds in (4, 6, 8):
            out = {}
            for a in ("plain", "pooled"):
                cs = [[colony(world, a, random.Random(f"{a}:{w}:{r}:{rounds}:{sigma}"), rounds, sigma) for r in range(runs)] for w, world in enumerate(worlds)]
                out[a] = ([statistics.fmean(c[0] for c in per) for per in cs], statistics.fmean(c[1] for per in cs for c in per))
            d = [x - y for x, y in zip(out["pooled"][0], out["plain"][0])]
            print(f"noise {sigma:.0f}, {rounds * 2:2} sessions | plain {statistics.fmean(out['plain'][0]):.3f} (checking {out['plain'][1]:.1f})  "
                  f"pooled {statistics.fmean(out['pooled'][0]):.3f} (checking {out['pooled'][1]:.1f}) | pooled - plain {statistics.fmean(d):+.3f} +-{statistics.stdev(d) / len(d) ** 0.5:.3f}  "
                  f"worlds where pooled is better {sum(x < 0 for x in d)}/{len(d)}", flush=True)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30, int(sys.argv[2]) if len(sys.argv) > 2 else 4)
