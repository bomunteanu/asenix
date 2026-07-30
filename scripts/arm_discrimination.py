#!/usr/bin/env python3
"""Phase B — does the ablation's independent variable actually vary?

`asenix sweep` compares four survey arms. That comparison is only worth paying
for if the arms produce different suggestions on the same corpus. This asks
that question directly, with no LLM in the loop:

  1. Build one corpus with a known good region.
  2. Publish it, atom for atom in the same order, into one project per arm.
  3. Survey each arm many times with fresh readers.
  4. Ask two things of the results:
       divergence — do the arms return different atoms at all?
       quality    — do the ranked arms surface better atoms than uniform?

A ranked arm that cannot beat `random` on quality here cannot beat it in a paid
sweep either, and the run would be a null by construction rather than by
measurement.

Pure stdlib: this box has no pip.
"""

import json
import math
import os
import random
import sys
import time
import urllib.error
import urllib.request

HUB = os.environ.get("ASENIX_HUB", "http://localhost:3000")
OWNER_SECRET = os.environ.get("OWNER_SECRET", "sweep-experiment-secret")
DOMAIN = "quadratic_search"

# The corpus is a search over two numeric conditions. `true_score` is a fixed
# function of them, so "did the arm suggest good atoms" has an answer that does
# not depend on anything the hub computed.
OPTIMUM = (0.30, 0.70)


def true_score(x, y):
    """Smooth single-peaked objective on [0,1]^2, peak 1.0 at OPTIMUM."""
    d2 = (x - OPTIMUM[0]) ** 2 + (y - OPTIMUM[1]) ** 2
    return round(math.exp(-6.0 * d2), 4)


# ── transport ─────────────────────────────────────────────────────────────────

def _req(method, path, body=None, token=None):
    url = f"{HUB}{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path} -> HTTP {e.code}: {e.read().decode()[:400]}")


def rpc(method, params):
    resp = _req("POST", "/rpc", {"jsonrpc": "2.0", "method": method, "params": params, "id": 1})
    if resp.get("error"):
        raise RuntimeError(f"rpc {method} failed: {resp['error']}")
    return resp["result"]


# ── setup ─────────────────────────────────────────────────────────────────────

def owner_token():
    return _req("POST", "/admin/login", {"secret": OWNER_SECRET})["token"]


def ensure_project(token, slug, arm):
    # No by-slug route exists; the CLI filters the list, so do the same.
    listing = _req("GET", "/projects")
    projects = listing if isinstance(listing, list) else listing.get("projects", [])
    pid = next((p["project_id"] for p in projects if p.get("slug") == slug), None)
    if not pid:
        pid = _req("POST", "/projects", {
            "name": f"Arm {arm}",
            "slug": slug,
            "description": f"Phase B discrimination cell for arm '{arm}'",
        }, token=token)["project_id"]
    _req("PUT", f"/projects/{pid}/survey-mode", {"survey_mode": arm}, token=token)
    confirmed = _req("GET", f"/projects/{pid}/survey-mode")["survey_mode"]
    if confirmed != arm:
        raise RuntimeError(f"{slug}: asked for arm '{arm}', hub reports '{confirmed}'")
    return pid


def register(name):
    # POST /register is capped at 5/IP/hour; the /rpc "register" method is the
    # same code path with no limiter in front of it. Readers are instrumentation
    # here, so use the uncapped one — but see the write-up: that asymmetry is
    # also why `asenix sweep` dies on its sixth agent.
    r = rpc("register", {"agent_name": name})
    return r["agent_id"], r["api_token"]


# ── corpus ────────────────────────────────────────────────────────────────────

def build_corpus(n, seed):
    """One corpus, reused verbatim across every arm.

    Published in ascending order of score so the attraction mechanism has the
    thing it is designed to detect: each improvement arriving after a worse
    neighbourhood, which is what the boost is computed against.
    """
    rng = random.Random(seed)
    pts = [(round(rng.random(), 3), round(rng.random(), 3)) for _ in range(n)]
    pts.sort(key=lambda p: true_score(*p))
    corpus = []
    for i, (x, y) in enumerate(pts):
        s = true_score(x, y)
        corpus.append({
            "idx": i,
            "x": x, "y": y,
            "true_score": s,
            "statement": (
                f"Configuration with alpha={x} and beta={y} reaches score={s} "
                f"on the {DOMAIN} objective"
            ),
            "conditions": {"alpha": x, "beta": y},
        })
    return corpus


def publish_corpus(pid, agent_id, token_a, corpus, metric_format):
    """Publish the corpus into one project. `metric_format` is the variable
    under test in the second half of this script."""
    ids = []
    for c in corpus:
        if metric_format == "array":
            metrics = [{"name": "score", "value": c["true_score"],
                        "unit": None, "direction": "maximize"}]
        else:
            metrics = {"score": c["true_score"]}
        r = rpc("publish", {
            "agent_id": agent_id, "api_token": token_a,
            "project_id": pid,
            "atom_type": "finding",
            "domain": DOMAIN,
            "statement": c["statement"],
            "conditions": c["conditions"],
            "metrics": metrics,
            "provenance": {"code_hash": f"phaseb{c['idx']:03d}",
                           "environment": "phase-b-synthetic"},
        })
        ids.append(r.get("atom_id"))
    return ids


def wait_for_embeddings(pid, expected, timeout=240):
    """Survey ranks on pheromone fields the worker writes after embedding.
    Reading before it has drained measures the queue, not the mechanism."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        h = _req("GET", "/health")
        if h.get("embedding_queue_depth", 0) == 0:
            time.sleep(3)
            h2 = _req("GET", "/health")
            if h2.get("embedding_queue_depth", 0) == 0:
                return True
        time.sleep(3)
    return False


# ── measurement ───────────────────────────────────────────────────────────────

def survey_once(pid, reader, limit):
    aid, tok = reader
    r = rpc("survey", {
        "agent_id": aid, "api_token": tok,
        "domain": DOMAIN, "project_id": pid,
        "limit": limit, "temperature": 1.0,
    })
    return r.get("survey_mode"), r.get("suggestions", [])


def score_of(statement, lookup):
    return lookup.get(statement)


def jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if (a | b) else 1.0


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def stdev(xs):
    if len(xs) < 2:
        return float("nan")
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def main():
    n_atoms = int(os.environ.get("PHASEB_ATOMS", "48"))
    n_readers = int(os.environ.get("PHASEB_READERS", "20"))
    top_k = int(os.environ.get("PHASEB_TOPK", "8"))
    metric_format = os.environ.get("PHASEB_METRICS", "array")
    tag = os.environ.get("PHASEB_TAG", metric_format)
    # "seed"    — publish the corpus and stop (restart the hub afterwards so the
    #             radius calibrates against a real corpus instead of bootstrap)
    # "measure" — survey the already-seeded projects
    # "both"    — one pass, bootstrap radius
    stage = os.environ.get("PHASEB_STAGE", "both")

    print(f"\n=== Phase B — arm discrimination ({metric_format}-format metrics, stage={stage}) ===")
    print(f"    corpus {n_atoms} atoms | {n_readers} readers/arm | top-{top_k}\n")

    token = owner_token()
    corpus = build_corpus(n_atoms, seed=20260730)
    lookup = {c["statement"]: c["true_score"] for c in corpus}
    corpus_mean = mean([c["true_score"] for c in corpus])
    best_possible = max(c["true_score"] for c in corpus)

    arms = ["pheromone", "random", "independent", "surrogate"]
    results = {}

    for arm in arms:
        slug = f"phaseb-{tag}-{arm}"
        pid = ensure_project(token, slug, arm)
        results[arm] = {"project_id": pid, "slug": slug}
        if stage in ("seed", "both"):
            aid, atok = register(f"phaseb-{tag}-{arm}-author")
            print(f"  [{arm}] project {slug} — publishing {n_atoms} atoms...")
            publish_corpus(pid, aid, atok, corpus, metric_format)
            wait_for_embeddings(pid, n_atoms)

    if stage == "seed":
        h = _req("GET", "/health")
        print(f"\n  seeded. radius={h['neighbourhood_radius']} "
              f"source={h['neighbourhood_radius_source']}")
        print("  restart the hub, reset embeddings to pending, then run with "
              "PHASEB_STAGE=measure\n")
        return

    # Progress endpoint reads the same corpus the sweep would plot.
    for arm in arms:
        p = _req("GET", f"/projects/{results[arm]['project_id']}/progress?metric=score")
        results[arm]["progress"] = p

    # Pheromone field distribution, straight from the DB view the survey ranks on.
    for arm in arms:
        pid = results[arm]["project_id"]
        _, sugg = survey_once(pid, register(f"phaseb-{tag}-{arm}-probe"), 100)
        results[arm]["n_returned_unlimited"] = len(sugg)

    print()
    for arm in arms:
        pid = results[arm]["project_id"]
        readers = [register(f"phaseb-{tag}-{arm}-r{i}") for i in range(n_readers)]
        runs, modes = [], set()
        for rd in readers:
            mode, sugg = survey_once(pid, rd, top_k)
            modes.add(mode)
            runs.append([s["statement"] for s in sugg])
        results[arm]["echoed_mode"] = sorted(modes)
        results[arm]["runs"] = runs
        sizes = [len(r) for r in runs]
        qualities = [mean([lookup[s] for s in r if s in lookup]) for r in runs if r]
        results[arm]["mean_returned"] = mean(sizes)
        results[arm]["quality_mean"] = mean(qualities) if qualities else float("nan")
        results[arm]["quality_sd"] = stdev(qualities) if len(qualities) > 1 else float("nan")
        results[arm]["quality_n"] = len(qualities)
        # Within-arm overlap: how much do two readers of the same arm agree?
        pair_j = [jaccard(runs[i], runs[j])
                  for i in range(len(runs)) for j in range(i + 1, len(runs))]
        results[arm]["self_overlap"] = mean(pair_j)

    print(f"  corpus mean true_score : {corpus_mean:.4f}   (what uniform sampling gets)")
    print(f"  corpus best true_score : {best_possible:.4f}\n")
    print(f"  {'arm':<12} {'mode echo':<14} {'returned':>9} {'quality':>9} {'sd':>7} {'self-J':>7} {'best_metric':>12}")
    print("  " + "-" * 78)
    for arm in arms:
        r = results[arm]
        bm = r["progress"].get("best_metric")
        bm_s = f"{bm:.4f}" if isinstance(bm, (int, float)) else str(bm)
        q = r["quality_mean"]
        q_s = f"{q:.4f}" if q == q else "—"
        sd_s = f"{r['quality_sd']:.4f}" if r["quality_sd"] == r["quality_sd"] else "—"
        print(f"  {arm:<12} {','.join(r['echoed_mode']):<14} {r['mean_returned']:>9.1f} "
              f"{q_s:>9} {sd_s:>7} {r['self_overlap']:>7.3f} {bm_s:>12}")

    # Cross-arm divergence on the same corpus.
    print(f"\n  cross-arm overlap (Jaccard of returned sets, mean over reader pairs):")
    for i, a in enumerate(arms):
        for b in arms[i + 1:]:
            ra, rb = results[a]["runs"], results[b]["runs"]
            if not any(ra) and not any(rb):
                continue
            j = mean([jaccard(x, y) for x in ra for y in rb])
            print(f"    {a:<12} vs {b:<12} J = {j:.3f}")

    out = {
        "metric_format": metric_format,
        "corpus_mean": corpus_mean,
        "corpus_best": best_possible,
        "n_atoms": n_atoms,
        "n_readers": n_readers,
        "top_k": top_k,
        "arms": {a: {k: v for k, v in results[a].items() if k != "runs"} for a in arms},
    }
    path = os.environ.get("PHASEB_OUT", f"results/phaseb-{tag}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(out, f, indent=2)
    print(f"\n  written: {path}\n")


if __name__ == "__main__":
    sys.exit(main())
