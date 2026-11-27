"""Geometry gate: does the hub's embedding distance track knob distance?

Publishes ~200 configurations into a fresh project on a real stage-0 hub,
encoded exactly as the ants publish them (stage0/encoding.py: same statement,
same conditions), waits until they are embedded, reads every pairwise cosine
distance from the stage-0 database, and reports the Spearman correlation
with Hamming distance plus the mean distance at 1, 2, 5 and 15 knobs changed.

Gate: Spearman >= 0.8 and those four means strictly increasing.

Separately reports how far apart the same configuration sits when published
as a `finding` and as a `negative_result` (the atom type is part of the
hub's structured vector), compared with one changed knob.

Usage: python3 stage0/geometry_check.py [--config config.stage0.toml] [--out results/stage0]
"""

import argparse
import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import encoding as E  # noqa: E402
import hubctl  # noqa: E402

DESIGN_DISTANCES = (1, 2, 5, 15)


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def spearman(xs, ys):
    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return num / den


def hamming(a, b):
    return sum(x != y for x, y in zip(a, b))


def variant(base, d, rng):
    v = list(base)
    for k in rng.sample(range(E.N_KNOBS), d):
        v[k] = rng.choice([l for l in range(E.N_LEVELS) if l != v[k]])
    return tuple(v)


def design(seed=0):
    rng = random.Random(f"geometry:{seed}")
    configs = []
    for _ in range(25):
        base = tuple(rng.randrange(E.N_LEVELS) for _ in range(E.N_KNOBS))
        configs.append(base)
        configs.extend(variant(base, d, rng) for d in DESIGN_DISTANCES)
    while len(configs) < 200:
        configs.append(tuple(rng.randrange(E.N_LEVELS) for _ in range(E.N_KNOBS)))
    type_probes = [tuple(rng.randrange(E.N_LEVELS) for _ in range(E.N_KNOBS)) for _ in range(10)]
    return configs, type_probes


def publish(hub, project_id, config, atom_type):
    agent, token = hub.register("geometry")
    res = hub.rpc("publish", {
        "agent_id": agent, "api_token": token, "atom_type": atom_type, "domain": E.DOMAIN,
        "project_id": project_id, "statement": E.STATEMENT, "conditions": E.encode(config),
        "metrics": [{"name": E.OBJECTIVE, "value": 50.0, "direction": "maximize"}],
    })
    assert not res.get("deduplicated")
    return res["atom_id"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(hubctl.ROOT, "config.stage0.toml"))
    ap.add_argument("--out", default=os.path.join(hubctl.ROOT, "results", "stage0"))
    ap.add_argument("--no-reset", action="store_true")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    configs, probes = design()
    proc = hubctl.HubProcess(os.path.abspath(args.config), os.path.join(args.out, "geometry_hub.log"))
    if not args.no_reset:
        hubctl.reset_sim_database()
    with proc:
        hub = hubctl.HubClient(proc.url, proc.env["OWNER_SECRET"])
        slug = f"geometry-{int(time.time())}"
        pid = hub.owner_post("/projects", {"name": slug, "slug": slug})["project_id"]
        by_id = {}
        for c in configs:
            by_id[publish(hub, pid, c, "finding")] = ("finding", c)
        for c in probes:
            by_id[publish(hub, pid, c, "finding")] = ("probe-finding", c)
            by_id[publish(hub, pid, c, "negative_result")] = ("probe-negative", c)
        hub.wait_settled(pid)
        rows = hubctl.psql(
            "SELECT a.atom_id, b.atom_id, (a.embedding <=> b.embedding)::float8 "
            "FROM atoms a JOIN atoms b ON a.atom_id < b.atom_id "
            f"WHERE a.project_id = '{pid}' AND b.project_id = '{pid}'")

    main_pairs, by_d, type_gap, probe_one_knob = [], {}, [], []
    for a, b, d in rows:
        (ta, ca), (tb, cb) = by_id[a], by_id[b]
        dist = float(d)
        if ta == "finding" and tb == "finding":
            h = hamming(ca, cb)
            main_pairs.append((h, dist))
            by_d.setdefault(h, []).append(dist)
        elif {ta, tb} == {"probe-finding", "probe-negative"} and ca == cb:
            type_gap.append(dist)

    hs = [h for h, _ in main_pairs]
    ds = [d for _, d in main_pairs]
    rho = spearman(hs, ds)
    means = {d: statistics.fmean(by_d[d]) for d in DESIGN_DISTANCES if d in by_d}
    increasing = all(means[a] < means[b] for a, b in zip(DESIGN_DISTANCES, DESIGN_DISTANCES[1:]))
    one = by_d.get(1, [])
    result = {
        "atoms": len(by_id),
        "pairs": len(main_pairs),
        "spearman_hamming": round(rho, 4),
        "mean_distance_at": {str(d): round(m, 5) for d, m in means.items()},
        "pairs_at": {str(d): len(by_d.get(d, [])) for d in DESIGN_DISTANCES},
        "predicted_distance_at": {
            str(d): round(E.predicted_distance(tuple([0] * E.N_KNOBS), tuple([1] * d + [0] * (E.N_KNOBS - d))), 5)
            for d in DESIGN_DISTANCES
        },
        "one_knob_distance_range": [round(min(one), 5), round(max(one), 5)] if one else None,
        "finding_vs_negative_same_config": {
            "mean": round(statistics.fmean(type_gap), 5) if type_gap else None,
            "pairs": len(type_gap),
            "relative_to_one_knob": round(statistics.fmean(type_gap) / means[1], 3) if type_gap and 1 in means else None,
        },
        "max_level_dot": round(E.MAX_LEVEL_DOT, 4),
        "statement": E.STATEMENT,
        "gate": {"spearman_at_least_0_8": rho >= 0.8, "means_strictly_increasing": increasing},
    }
    result["passed"] = all(result["gate"].values())
    with open(os.path.join(args.out, "geometry_gate.json"), "w") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))
    sys.exit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
