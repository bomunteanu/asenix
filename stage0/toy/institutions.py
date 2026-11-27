"""Two doctrines as rules for agents on the toy hub — a thought experiment in code.

Same worlds, same 16 agents, same 25 rounds, one evaluation per agent per round.
"Growth" is how far the economy's best result gets towards the optimum.

What the world needs for either doctrine to have a case (from the readings):
  * results are noisy: a published number is the true score plus noise (sd `sigma`);
  * tacit knowledge: whoever ran an experiment knows its outcome better than the
    published number says — a private reading with noise sd `kappa * sigma`.

Regimes
  list      Memoryless agents follow a public top-10 leaderboard (stage 0's winner).
  trail     Memoryless agents follow a leaderboard built on a trail that pools
            nearby published results (the noise screen's winner).
  ordo      Rules, not direction (Hayek; Eucken). Every agent has the same budget
            and the same public record, picks its own work, keeps what it has
            verified itself, and copies a public result only after checking it
            privately. Nobody is told what to do, nobody is rescued, nobody holds
            an exclusive claim, and the rule-setter ranks nobody.
  keiretsu  Guided groups (Johnson; Dore; Dyer). Agents sit in stable groups that
            pool private readings, agree on one line of work and split the next
            steps between them without overlap. A council meets every few rounds:
            groups show each other their verified best and laggards adopt the
            leader's. The centre runs a contest at each council (the group that
            progressed least lends a member to the one that progressed most) and
            may hold a map of where the frontier is, which groups follow on trust.

Maps (keiretsu only): "good" knows half of the true best basin's settings
(catching up to a known frontier); "misleading" knows half of the trap's
(the centre backs the sector with the best early returns).

Predictions written before the first run, each taken from the doctrine's own
stated conditions:
  P1  No noise: `list` is at least as good as both doctrines (no knowledge problem).
  P2  With noise and tacit knowledge: `ordo` and `keiretsu` both beat `list`.
  P3  With a good map: `keiretsu` beats everything (catch-up).
  P4  With a misleading map: `keiretsu` is worse than `ordo` (no exit from a wrong plan).
  P5  Without tacit knowledge (kappa = 1): the doctrines lose their edge over `trail`.

Added 2026-11-25, before its first run — a market for information:
  market    Rules as in `ordo`, plus a market. Whoever evaluates a configuration
            owns its listing: the hub shows a sneak peek (the noisy published
            number) and the owner posts an ask price, its claim of how good the
            result really is. The board ranks listings by price. An agent buys the
            best listing whose price beats what it already has (a fixed fee to the
            owner) and then builds on it WITHOUT re-checking it — the price stands
            in for the check `ordo` agents must do themselves. Anyone who takes an
            independent private reading of a listing bids: the price moves to the
            mean of the ask and all such readings.
            Sellers are `honest` (ask = private reading) or `opportunist`
            (ask = the better-looking of private reading and sneak peek: bad news
            is hidden behind a lucky number).
            Liability (`audit` > 0): a buyer re-runs its purchase with that
            probability. If the ask overstated the result beyond what private noise
            allows, the ask is struck, the seller pays a penalty, its credibility
            halves (its other unaudited asks are marked down towards the cautious
            sneak peek) and it prices honestly from then on.
  Predictions:
  M1  Honest market: about as good as one group of 16, clearly better than `ordo` and `list`.
  M2  Opportunists without liability: no better than `list` (a market for lemons).
  M3  Opportunists with liability: most of M1 recovered; price again tracks true quality.
  M4  A leaderboard fed the precise readings is about as good as one group of 16:
      the public list is not a small pool, it is a thin channel.

Added later on 2026-11-25, before its first run — the sealed market:
  sealed    The market as first imagined: the recipe (the configuration) is
            withheld until you pay. Before buying, an agent sees only the sneak
            peek, the price, the seller's record and how many independent readings
            back the listing. Prices are real costs and agents live on what they
            earn:
              * income each round = (true score of the result you work from,
                above a typical random result) / 10 credits;
              * a seller asks `multiple` rounds of the income its result would
                yield if its claim is true, so the price states the claim;
              * a buyer works out the claim from the price, marks it down by the
                seller's record and its own caution, and buys the listing with the
                largest surplus = extra income over the remaining rounds - price,
                if it can afford it;
              * nobody can see, build on or avoid repeating a result it has not
                bought; an agent only knows what it ran or paid for.
            Sellers and liability as in `market` (a struck ask is refunded twice over).
  Predictions:
  S1  Honest sealed market is worse than the honest open market and than one
      group of 16: the paywall slows diffusion and effort gets repeated.
  S2  It is still better than `list` and `ordo`.
  S3  Dear recipes do worse than cheap ones, and leave wealth more concentrated.
  S4  Opportunists without liability: no better than `list`.

Added 2026-11-25 (third addition), before its first run — a formal verifier:
  The hub re-runs a listed configuration itself and so reads it as precisely as
  the agent that ran it (an independent reading at the private noise level). If
  the seller's claim overstates that reading beyond what private noise allows,
  the claim is struck, the price is reset to what the certified reading
  justifies, and the seller's record is marked down; an opportunist caught once
  prices honestly afterwards. The certified reading counts in every buyer's
  estimate from then on.
    verifier="listing"  every result is re-run when it is listed;
    verifier="sale"     a result is re-run the first time someone tries to buy
                        it; a failed check cancels that sale.
  The verifier's runs are compute. `neutral=True` charges them to the same
  total budget as every other regime (16 x 25 evaluations).
  Predictions:
  V1  Verifier at listing, its compute not counted: the opportunists' market
      recovers to at least the honest sealed market.
  V2  Verifier at listing, compute counted: clearly worse than the honest sealed
      market (about half the budget goes on checking), still better than no law.
  V3  Verifier at first sale, compute counted: most of the honest level at a
      small cost in runs — the efficient design.
  V4  With honest sellers the verifier still strikes some claims: about 2% of checks.

Usage: python3 stage0/toy/institutions.py [main|ablate|market|sealed|verifier]
"""
import json
import math
import os
import random
import statistics
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import toy_hub as T  # noqa: E402
from toy_hub import W  # noqa: E402

Z = 1.0          # caution: a result is valued at mean - Z * sd / sqrt(readings)
EARLY = T.EARLY_ROUND


class Evidence:
    """Readings of configurations at one noise level."""

    def __init__(self, sd):
        self.sd, self.d = sd, {}

    def add(self, cfg, x):
        rec = self.d.setdefault(cfg, [0.0, 0])
        rec[0] += x; rec[1] += 1

    def has(self, cfg):
        return cfg in self.d

    def value(self, cfg):
        s, n = self.d[cfg]
        return s / n - Z * self.sd / math.sqrt(n)

    def best(self):
        return max(self.d, key=lambda c: (self.value(c), c))


class Lab:
    """The world plus the public record; hands out public and private readings."""

    def __init__(self, family, world_seed, run_seed, sigma, kappa):
        self.world = W.make_world(family, world_seed)
        self.tag = f"{world_seed}:{run_seed}"
        self.sigma, self.kappa = sigma, kappa
        self.public = Evidence(sigma)
        self.count, self.best_true, self.evals = {}, -1.0, 0

    def evaluate(self, cfg, private):
        true = self.world.score(cfg)
        k = self.count.get(cfg, 0); self.count[cfg] = k + 1
        g = lambda kind, sd: random.Random(f"{kind}:{self.tag}:{cfg}:{k}").gauss(0.0, sd) if sd else 0.0  # noqa: E731
        self.public.add(cfg, true + g("noise", self.sigma))
        private.add(cfg, true + g("priv", self.sigma * self.kappa))
        self.best_true = max(self.best_true, true); self.evals += 1

    def board(self, k=10):
        """The public top-k, valued with the same caution as everything else."""
        return sorted(self.public.d, key=lambda c: (-self.public.value(c), c))[:k]

    def regret(self, true_score):
        return (self.world.optimum - true_score) / (self.world.optimum - self.world.median_random)


def fresh_move(base, rng, taken):
    for _ in range(40):
        child = W.mutate(base, rng)
        if child not in taken:
            return child
    return W.mutate(base, rng)


def make_map(world, kind):
    """Half of the settings of the true best basin ("good") or of the trap ("misleading")."""
    if not kind:
        return {}
    want = {"good": "global", "misleading": "trap"}[kind]
    out = {}
    for m in world.motifs:
        if world.basins[m.basin] == want:
            half = (len(m.knobs) + 1) // 2 if want == "trap" else len(m.knobs) // 2
            for k, t in list(zip(m.knobs, m.targets))[:half]:
                out[k] = t
    return out


def start_config(world, run_seed, ant, plan):
    cfg = list(world.random_config(random.Random(f"ant:{run_seed}:1:{ant}")))   # as in toy_hub round 1
    for k, t in plan.items():
        cfg[k] = t
    return tuple(cfg)


def run_ordo(family, world_seed, run_seed, sigma=0.0, kappa=1 / 3, ants=16, rounds=25, imitate=True):
    lab = Lab(family, world_seed, run_seed, sigma, kappa)
    mem = [Evidence(sigma * kappa) for _ in range(ants)]
    for a in range(ants):
        lab.evaluate(start_config(lab.world, run_seed, a, {}), mem[a])
    early = lab.best_true
    for rnd in range(2, rounds + 1):
        board = lab.board()
        known = set(lab.public.d)
        plans = []
        for a in range(ants):
            rng = random.Random(f"ant:{run_seed}:{rnd}:{a}")
            base = mem[a].best()
            rival = next((c for c in board if not mem[a].has(c)), None)
            if imitate and rival is not None and lab.public.value(rival) > mem[a].value(base):
                if sigma == 0:
                    mem[a].add(rival, lab.public.d[rival][0] / lab.public.d[rival][1])
                    base = rival
                else:
                    plans.append((a, rival))          # check it privately before building on it
                    continue
            plans.append((a, fresh_move(base, rng, known)))
        for a, cfg in plans:
            lab.evaluate(cfg, mem[a])
        if rnd == EARLY:
            early = lab.best_true
    bases = [m.best() for m in mem]
    handed = max(range(ants), key=lambda a: mem[a].value(bases[a]))
    return {"picked": lab.regret(lab.world.score(bases[handed])), "found": lab.regret(lab.best_true),
            "early": lab.regret(early), "lines": len(set(bases))}


def run_keiretsu(family, world_seed, run_seed, sigma=0.0, kappa=1 / 3, ants=16, rounds=25,
                 groups=4, council=5, contest=True, plan=None):
    lab = Lab(family, world_seed, run_seed, sigma, kappa)
    guide = make_map(lab.world, plan)
    member = [list(range(g, ants, groups)) for g in range(groups)]
    mem = [Evidence(sigma * kappa) for _ in range(groups)]
    for g in range(groups):
        for a in member[g]:
            lab.evaluate(start_config(lab.world, run_seed, a, guide), mem[g])
    mark = [mem[g].value(mem[g].best()) for g in range(groups)]
    early = lab.best_true
    for rnd in range(2, rounds + 1):
        if council and groups > 1 and (rnd - 1) % council == 0:
            shown = [(mem[g].best(), list(mem[g].d[mem[g].best()])) for g in range(groups)]
            value = [mem[g].value(shown[g][0]) for g in range(groups)]
            lead = max(range(groups), key=lambda g: value[g])
            for g in range(groups):                     # laggards adopt the leader's verified best
                if g != lead and value[lead] > value[g] and not mem[g].has(shown[lead][0]):
                    mem[g].d[shown[lead][0]] = list(shown[lead][1])
            if contest:
                progress = [value[g] - mark[g] for g in range(groups)]
                worst = min(range(groups), key=lambda g: progress[g])
                top = max(range(groups), key=lambda g: progress[g])
                if worst != top and len(member[worst]) > 2:
                    member[top].append(member[worst].pop())
            mark = [mem[g].value(mem[g].best()) for g in range(groups)]
        taken = set(lab.public.d)
        plans = []
        for g in range(groups):
            base = mem[g].best()
            for a in member[g]:
                child = fresh_move(base, random.Random(f"ant:{run_seed}:{rnd}:{a}"), taken)
                taken.add(child)                         # members never duplicate each other
                plans.append((g, child))
        for g, cfg in plans:
            lab.evaluate(cfg, mem[g])
        if rnd == EARLY:
            early = lab.best_true
    bases = [mem[g].best() for g in range(groups)]
    handed = max(range(groups), key=lambda g: mem[g].value(bases[g]))
    return {"picked": lab.regret(lab.world.score(bases[handed])), "found": lab.regret(lab.best_true),
            "early": lab.regret(early), "lines": len(set(bases))}


def _spearman(xs, ys):
    def rank(v):
        o = sorted(range(len(v)), key=lambda i: v[i]); r = [0.0] * len(v)
        for pos, i in enumerate(o):
            r[i] = pos
        return r
    a, b = rank(xs), rank(ys)
    m = (len(a) - 1) / 2
    den = sum((x - m) ** 2 for x in a)
    return sum((x - m) * (y - m) for x, y in zip(a, b)) / den if den else 0.0


def run_market(family, world_seed, run_seed, sigma=0.0, kappa=1 / 3, ants=16, rounds=25,
               sellers="honest", audit=0.0, fee=1.0, penalty=5.0):
    lab = Lab(family, world_seed, run_seed, sigma, kappa)
    sd = sigma * kappa
    mem = [Evidence(sd) for _ in range(ants)]
    wealth, cred, burned = [10.0] * ants, [1.0] * ants, [False] * ants
    listings = {}
    stats = {"purchases": 0, "audits": 0, "breaches": 0}

    def reading(a, cfg):
        return mem[a].d[cfg][0] / mem[a].d[cfg][1]

    def post(a, cfg):
        if cfg in listings:                          # an independent reading is a bid
            if listings[cfg]["owner"] != a:
                listings[cfg]["readings"].append(reading(a, cfg))
            return
        priv, peek = reading(a, cfg), lab.public.d[cfg][0] / lab.public.d[cfg][1]
        hide = sellers == "opportunist" and not burned[a]
        listings[cfg] = {"owner": a, "ask": max(priv, peek) if hide else priv, "peek": peek,
                         "readings": [], "struck": False}

    def price(cfg):
        L = listings[cfg]
        vals = list(L["readings"])
        if not L["struck"]:
            cautious = L["peek"] - Z * sigma         # what the sneak peek alone would justify
            vals.append(cautious + cred[L["owner"]] * (L["ask"] - cautious))
        return statistics.fmean(vals), len(vals)

    def value(cfg):
        p, n = price(cfg)
        return p - Z * sd / math.sqrt(n)

    for a in range(ants):
        cfg = start_config(lab.world, run_seed, a, {})
        lab.evaluate(cfg, mem[a]); post(a, cfg)
    early = lab.best_true
    for rnd in range(2, rounds + 1):
        board = sorted(listings, key=lambda c: (-value(c), c))[:10]
        known = set(lab.public.d)
        plans = []
        for a in range(ants):
            rng = random.Random(f"ant:{run_seed}:{rnd}:{a}")
            base = mem[a].best()
            offer = next((c for c in board if not mem[a].has(c) and listings[c]["owner"] != a), None)
            if offer is not None and wealth[a] >= fee and value(offer) > mem[a].value(base):
                wealth[a] -= fee; wealth[listings[offer]["owner"]] += fee; stats["purchases"] += 1
                if audit and rng.random() < audit:
                    plans.append((a, offer, True))   # spend this round re-running the purchase
                    continue
                p, n = price(offer)
                mem[a].d[offer] = [p * n, n]         # trust the price
                base = offer
            plans.append((a, fresh_move(base, rng, known), False))
        for a, cfg, is_audit in plans:
            lab.evaluate(cfg, mem[a])
            if not is_audit:
                post(a, cfg)
                continue
            stats["audits"] += 1
            L, r = listings[cfg], reading(a, cfg)
            L["readings"].append(r)
            if not L["struck"] and L["ask"] - r > 2 * math.sqrt(2) * sd + 1e-9:
                L["struck"] = True; stats["breaches"] += 1
                s = L["owner"]
                pay = min(wealth[s], penalty)
                wealth[s] -= pay; wealth[a] += pay
                cred[s] *= 0.5; burned[s] = True
        if rnd == EARLY:
            early = lab.best_true
    handed = max(listings, key=lambda c: (value(c), c))
    cfgs = list(listings)
    truth = [lab.world.score(c) for c in cfgs]
    return {"picked": lab.regret(lab.world.score(handed)), "found": lab.regret(lab.best_true),
            "early": lab.regret(early), "lines": len({m.best() for m in mem}),
            "price_tracks_truth": _spearman([price(c)[0] for c in cfgs], truth),
            "peek_tracks_truth": _spearman([listings[c]["peek"] for c in cfgs], truth),
            "purchases": stats["purchases"] / lab.evals, "audits": stats["audits"] / lab.evals,
            "breaches": float(stats["breaches"]), "richest_share": max(wealth) / sum(wealth)}


def run_sealed(family, world_seed, run_seed, sigma=0.0, kappa=1 / 3, ants=16, rounds=25,
               sellers="honest", audit=0.0, multiple=0.5, start_wealth=5.0, unit=10.0,
               verifier=None, neutral=False):
    lab = Lab(family, world_seed, run_seed, sigma, kappa)
    sd, floor = sigma * kappa, lab.world.median_random
    mem = [Evidence(sd) for _ in range(ants)]
    wealth, cred, burned = [start_wealth] * ants, [1.0] * ants, [False] * ants
    bought = [0] * ants
    listings = {}
    stats = {"purchases": 0, "audits": 0, "breaches": 0, "income": 0.0, "verifier": 0, "cancelled": 0}

    def reading(a, cfg):
        return mem[a].d[cfg][0] / mem[a].d[cfg][1]

    def certify(cfg):
        """The hub re-runs a listing itself. False if the claim did not survive."""
        L = listings[cfg]
        if L.get("certified"):
            return True
        stats["verifier"] += 1
        v = lab.world.score(cfg) + (random.Random(f"verif:{lab.tag}:{cfg}").gauss(0.0, sd) if sd else 0.0)
        L["readings"].append(v); L["certified"] = True
        if not L["struck"] and L["claim"] - v > 2 * math.sqrt(2) * sd + 1e-9:
            L["struck"] = True; stats["breaches"] += 1
            L["price"] = max(0.1, (v - floor) / unit * multiple)
            cred[L["owner"]] *= 0.5; burned[L["owner"]] = True
            return False
        return True

    def post(a, cfg):
        if cfg in listings:                          # the hub recognises an independent rediscovery
            if listings[cfg]["owner"] != a:
                listings[cfg]["readings"].append(reading(a, cfg))
            return
        priv, peek = reading(a, cfg), lab.public.d[cfg][0] / lab.public.d[cfg][1]
        hide = sellers == "opportunist" and not burned[a]
        claim = max(priv, peek) if hide else priv
        listings[cfg] = {"owner": a, "claim": claim, "peek": peek, "readings": [], "struck": False,
                         "price": max(0.1, (claim - floor) / unit * multiple)}
        if verifier == "listing":
            certify(cfg)

    def quality(cfg):
        """What a buyer infers: the claim the price states, marked down by the seller's record."""
        L = listings[cfg]
        vals = list(L["readings"])
        if not L["struck"]:
            stated = floor + unit * L["price"] / multiple
            cautious = L["peek"] - Z * sigma
            vals.append(cautious + cred[L["owner"]] * (stated - cautious))
        return statistics.fmean(vals), len(vals)

    def value(cfg):
        q, n = quality(cfg)
        return q - Z * sd / math.sqrt(n)

    for a in range(ants):
        cfg = start_config(lab.world, run_seed, a, {})
        lab.evaluate(cfg, mem[a]); post(a, cfg)
    early = lab.best_true
    rnd = 1
    while True:
        rnd += 1
        if (lab.evals + stats["verifier"] >= ants * rounds) if neutral else (rnd > rounds):
            break
        remaining = max(1, rounds - rnd + 1)
        offers = [(c, value(c), listings[c]["price"], listings[c]["owner"]) for c in listings]
        plans = []
        for a in range(ants):
            rng = random.Random(f"ant:{run_seed}:{rnd}:{a}")
            base = mem[a].best()
            earned = max(0.0, lab.world.score(base) - floor) / unit
            wealth[a] += earned; stats["income"] += earned
            own = mem[a].value(base)
            pick, surplus = None, 0.0
            for c, v, price, owner in offers:
                if owner == a or price > wealth[a] or mem[a].has(c):
                    continue
                gain = (v - own) / unit * remaining - price
                if gain > surplus:
                    pick, surplus = c, gain
            if pick is not None and verifier == "sale" and not certify(pick):
                pick = None                          # the claim did not survive the check: no sale
                stats["cancelled"] += 1
            if pick is not None and verifier:
                price = listings[pick]["price"]      # re-decide at the certified value
                if price > wealth[a] or (value(pick) - own) / unit * remaining - price <= 0:
                    pick = None
            if pick is not None:
                price = listings[pick]["price"]
                wealth[a] -= price; wealth[listings[pick]["owner"]] += price
                stats["purchases"] += 1; bought[a] += 1
                if audit and rng.random() < audit:
                    plans.append((a, pick, True))
                    continue
                q, n = quality(pick)
                mem[a].d[pick] = [q * n, n]
                base = pick
            plans.append((a, fresh_move(base, rng, set(mem[a].d)), False))   # it knows only its own
        for a, cfg, is_audit in plans:
            lab.evaluate(cfg, mem[a])
            if not is_audit:
                post(a, cfg)
                continue
            stats["audits"] += 1
            L, r = listings[cfg], reading(a, cfg)
            L["readings"].append(r)
            if not L["struck"] and L["claim"] - r > 2 * math.sqrt(2) * sd + 1e-9:
                L["struck"] = True; stats["breaches"] += 1
                s = L["owner"]
                pay = min(wealth[s], 2 * L["price"])
                wealth[s] -= pay; wealth[a] += pay
                cred[s] *= 0.5; burned[s] = True
        if rnd == EARLY:
            early = lab.best_true
    handed = max(listings, key=lambda c: (value(c), c))
    cfgs = list(listings)
    truth = [lab.world.score(c) for c in cfgs]
    work = [lab.world.score(m.best()) for m in mem]
    return {"picked": lab.regret(lab.world.score(handed)), "found": lab.regret(lab.best_true),
            "early": lab.regret(early),
            "typical_agent": lab.regret(statistics.median(work)), "worst_agent": lab.regret(min(work)),
            "price_tracks_truth": _spearman([listings[c]["price"] for c in cfgs], truth),
            "repeats": 1 - len(lab.count) / lab.evals, "never_bought": sum(b == 0 for b in bought) / ants,
            "purchases": stats["purchases"] / ants, "audits": stats["audits"] / lab.evals,
            "breaches": float(stats["breaches"]), "richest_share": max(wealth) / sum(wealth),
            "verifier_runs": stats["verifier"] / lab.evals, "agent_runs": float(lab.evals),
            "strike_rate": stats["breaches"] / stats["verifier"] if stats["verifier"] else 0.0}


def _job(job):
    name, regime, kw = job
    regime = dict(regime)
    kind = regime.pop("kind")
    if kind == "colony":
        kw = dict(kw); kappa = kw.pop("kappa", 1 / 3)
        if regime.pop("precise", False):             # the list sees what the owners see
            kw["sigma"] = kw["sigma"] * kappa
        out = T.run_colony(regime, **kw)
    elif kind == "market":
        out = run_market(**kw, **regime)
    elif kind == "sealed":
        out = run_sealed(**kw, **regime)
    elif kind == "ordo":
        out = run_ordo(**kw, **regime)
    else:
        out = run_keiretsu(**kw, **regime)
    out.update(name=name, world=kw["world_seed"], seed=kw["run_seed"])
    return out


def compare(pool, title, regimes, worlds, seeds, reference, family="deceptive", extra=(), **kw):
    jobs = [(n, r, dict(family=family, world_seed=w, run_seed=s, **kw)) for n, r in regimes.items() for w in worlds for s in seeds]
    by = {}
    for r in pool.map(_job, jobs, chunksize=2):
        by.setdefault(r["name"], {})[(r["world"], r["seed"])] = r
    print(f"\n{title}  ({len(worlds)} worlds x {len(seeds)} seeds)")
    print(f"  {'regime':34s} {'left at end':>11s} {'vs ' + reference:>28s} {'left at round 8':>15s} {'best seen':>9s}")
    rows = {}
    for name in regimes:
        rs = by[name]
        f = lambda k: statistics.fmean(v[k] for v in rs.values())  # noqa: E731
        ci = ""
        if name != reference:
            pairs = [(k[0], rs[k]["picked"] - by[reference][k]["picked"]) for k in rs]
            ci = "{:+.3f} [{:+.3f}, {:+.3f}]".format(statistics.fmean(d for _, d in pairs), *T.bootstrap_ci(pairs))
        more = "".join(f"  {k} {f(k):.2f}" for k in extra if all(k in v for v in rs.values()))
        print(f"  {name:34s} {f('picked'):11.3f} {ci:>28s} {f('early'):15.3f} {f('found'):9.3f}{more}")
        rows[name] = {"end": f("picked"), "round8": f("early"), "found": f("found"), "vs_reference": ci,
                      **{k: f(k) for k in extra if all(k in v for v in rs.values())}}
    return rows


LIST = {"kind": "colony", "show": "top", "rank": "obs"}
TRAIL = {"kind": "colony", "show": "top", "rank": "field"}
MAIN = {
    "list (leaderboard)": LIST,
    "trail (pooled)": TRAIL,
    "ordo (rules, no direction)": {"kind": "ordo"},
    "keiretsu, no map": {"kind": "keiretsu"},
    "keiretsu + good map": {"kind": "keiretsu", "plan": "good"},
    "keiretsu + misleading map": {"kind": "keiretsu", "plan": "misleading"},
}
ABLATIONS = {
    "list (leaderboard)": LIST,
    "ordo": {"kind": "ordo"},
    "ordo, no copying": {"kind": "ordo", "imitate": False},
    "keiretsu": {"kind": "keiretsu"},
    "keiretsu, no contest": {"kind": "keiretsu", "contest": False},
    "keiretsu, no council": {"kind": "keiretsu", "council": 0, "contest": False},
    "keiretsu, council every round": {"kind": "keiretsu", "council": 1},
    "keiretsu, one group of 16": {"kind": "keiretsu", "groups": 1},
    "keiretsu, 8 groups of 2": {"kind": "keiretsu", "groups": 8},
}

MARKET = {
    "list (leaderboard)": LIST,
    "list fed precise readings": {"kind": "colony", "show": "top", "rank": "obs", "precise": True},
    "trail (pooled)": TRAIL,
    "ordo (check it yourself)": {"kind": "ordo"},
    "keiretsu, 4 groups": {"kind": "keiretsu"},
    "one group of 16": {"kind": "keiretsu", "groups": 1},
    "market, honest sellers": {"kind": "market"},
    "market, honest + 25% audits": {"kind": "market", "audit": 0.25},
    "market, opportunists, no law": {"kind": "market", "sellers": "opportunist"},
    "market, opportunists + 25% audits": {"kind": "market", "sellers": "opportunist", "audit": 0.25},
    "market, opportunists + 50% audits": {"kind": "market", "sellers": "opportunist", "audit": 0.50},
}

SEALED = {
    "list (leaderboard)": LIST,
    "list fed precise readings": {"kind": "colony", "show": "top", "rank": "obs", "precise": True},
    "ordo (check it yourself)": {"kind": "ordo"},
    "one group of 16": {"kind": "keiretsu", "groups": 1},
    "open market, honest": {"kind": "market"},
    "sealed, honest, cheap": {"kind": "sealed", "multiple": 0.5},
    "sealed, honest, dear": {"kind": "sealed", "multiple": 2.0},
    "sealed, opportunists, no law": {"kind": "sealed", "sellers": "opportunist"},
    "sealed, opportunists + 25% audits": {"kind": "sealed", "sellers": "opportunist", "audit": 0.25},
    "sealed, opportunists + 50% audits": {"kind": "sealed", "sellers": "opportunist", "audit": 0.50},
}

OPP = {"kind": "sealed", "sellers": "opportunist"}
VERIFIER = {
    "list (leaderboard)": LIST,
    "one group of 16": {"kind": "keiretsu", "groups": 1},
    "sealed, honest": {"kind": "sealed"},
    "sealed, opportunists, no law": OPP,
    "opportunists + 50% buyer audits": dict(OPP, audit=0.50),
    "opp. + verifier at listing (free)": dict(OPP, verifier="listing"),
    "opp. + verifier at listing": dict(OPP, verifier="listing", neutral=True),
    "opp. + verifier at sale (free)": dict(OPP, verifier="sale"),
    "opp. + verifier at sale": dict(OPP, verifier="sale", neutral=True),
    "honest + verifier at sale": {"kind": "sealed", "verifier": "sale", "neutral": True},
    "honest + verifier at listing": {"kind": "sealed", "verifier": "listing", "neutral": True},
}

if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "main"
    worlds, seeds, out = range(7000, 7020), [1, 2, 3], {}
    with Pool(10) as pool:
        if what == "main":
            for sigma in (0.0, 3.0, 6.0):
                out[f"deceptive/sigma={sigma}"] = compare(pool, f"DECEPTIVE worlds, noise sd {sigma}, tacit knowledge on", MAIN, worlds, seeds, "list (leaderboard)", sigma=sigma)
            smooth = {k: v for k, v in MAIN.items() if "misleading" not in k}
            out["smooth/sigma=6.0"] = compare(pool, "SMOOTH worlds, noise sd 6.0, tacit knowledge on", smooth, worlds, seeds, "list (leaderboard)", family="smooth", sigma=6.0)
            out["deceptive/sigma=6.0/kappa=1"] = compare(pool, "DECEPTIVE worlds, noise sd 6.0, NO tacit knowledge (private reading as noisy as the published one)", MAIN, worlds, seeds, "list (leaderboard)", sigma=6.0, kappa=1.0)
        if what == "market":
            cols = ("price_tracks_truth", "peek_tracks_truth", "breaches", "audits", "richest_share")
            for sigma in (6.0, 3.0, 0.0):
                out[f"market/sigma={sigma}"] = compare(pool, f"MARKET FOR INFORMATION — deceptive worlds, noise sd {sigma}", MARKET,
                                                       range(8000, 8020), seeds, "list (leaderboard)", extra=cols, sigma=sigma)
        if what == "sealed":
            cols = ("typical_agent", "worst_agent", "price_tracks_truth", "repeats", "purchases", "never_bought", "breaches", "richest_share")
            for sigma in (6.0, 3.0):
                out[f"sealed/sigma={sigma}"] = compare(pool, f"SEALED MARKET — deceptive worlds, noise sd {sigma}", SEALED,
                                                       range(9000, 9020), seeds, "list (leaderboard)", extra=cols, sigma=sigma)
        if what == "verifier":
            cols = ("typical_agent", "price_tracks_truth", "repeats", "breaches", "strike_rate", "verifier_runs", "agent_runs")
            for sigma in (6.0, 3.0):
                out[f"verifier/sigma={sigma}"] = compare(pool, f"FORMAL VERIFIER — deceptive worlds, noise sd {sigma}", VERIFIER,
                                                         range(9500, 9520), seeds, "list (leaderboard)", extra=cols, sigma=sigma)
        if what == "ablate":
            for sigma in (0.0, 6.0):
                out[f"ablate/sigma={sigma}"] = compare(pool, f"WHICH PART DOES THE WORK — deceptive worlds, noise sd {sigma}", ABLATIONS, worlds, seeds, "list (leaderboard)", sigma=sigma)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "results", "stage0", f"toy_institutions_{what}.json")
    json.dump(out, open(path, "w"), indent=1)
