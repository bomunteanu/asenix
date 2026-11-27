# Candidate open problems for agent colonies: fact sheet

Compiled 2026-11-26. About 25 tool calls, no code run.

**Provenance tags:**
- **[opened]**: I fetched the primary page. The fetch tool passes pages through a summariser, so treat the 3rd and later significant digits of transcribed tables as "very likely right", not "proof-read".
- **[snippet]**: the number came from a search-result snippet only.
- **[memory]**: my own background knowledge, not checked tonight.

---

## Ranking

These are ranked against the hard constraints (pure-Python checker, instance defined in a few lines, exact-instance best-known value, evidence of difficulty) and the soft preferences.

| Rank | Candidate | Hard 1 (pure Python, in-line instance) | Hard 2 (best-known for exact instance) | Hard 3 (not one-sitting) | Main problem |
|---|---|---|---|---|---|
| 1 | **B. Equal circles in a square (max-min distance)** | yes, O(n^2) checker, instance = n | yes, 12 digits for every n, proofs for n <= 30 and n = 36 | yes for n >= ~35 (decades of record improvements) [memory on history] | Warm-starting from shared coordinates turns it into a relay; decide whether programs may embed coordinates |
| 2 | **A. Sum of radii in unit square, n=26 / 32** | yes (no scipy, so agents must write their own optimiser) | yes | weakly: the ceiling has been hit by many systems | Saturated. 2.635983 (n=26) and 2.93957 (n=32) are reached by >= 4 independent systems, and by a global NLP solver in minutes. Little room is left; the tolerance policy changes the last ~3e-7 |
| 3 | **D. Online bin packing, Weibull** | generator yes (stdlib `random.weibullvariate`); runtime tight at 5k items | **no**: published numbers are on unseeded random instances, so they are only comparable in distribution | yes | No exact-instance record. Pure-Python simulation of 5x5k items is too slow; 1k items fits. Lower-bound definitions differ (L1 vs L2) |
| 4 | **C. Heilbronn / max-min distance ratio** | yes, cheap | values only to 3-4 digits (Heilbronn); ratio improved by solvers | weak, because solvers improve these in minutes | Few sizes, imprecise records, saturated by NLP solvers |
| 5 | F. LABS | yes, O(N^2) energy | exact optima to N=66 (not opened) | small N exhaustively solved; N > 66 is open-ended | Records beyond 66 are less canonical; not verified tonight |
| 6 | F. Thomson | O(n^2) energy; gradient loop slow in pure Python for large n | tabulated (not opened) | small n is easy for multistart | Easy at small n, too slow at large n in pure Python |
| 7 | E. Polyomino (Frontier-CS) | **fails**: C++17, 70 hidden test cases, 2 s per instance in the scorer | prior best 0.894 / 0.945 | yes | Cannot be reproduced without downloading Frontier-CS; the instances are hidden |

**Recommendation:** B, run over a set of unproven n values (for example 31-35 and 37-60), scored as d/d_record per n, plus a few proven n values as calibration. A is the fallback only if you want a problem whose ceiling is known and a "time to ceiling" metric.

---

## A. Circle packing, maximise sum of radii in a unit square

**Statement for the agent brief.** Place n circles (x_i, y_i, r_i), r_i >= 0, inside [0,1]^2 so that:
- containment holds: r_i <= x_i <= 1 - r_i and r_i <= y_i <= 1 - r_i;
- circles do not overlap: sqrt((x_i-x_j)^2 + (y_i-y_j)^2) >= r_i + r_j for all i < j.

Maximise sum r_i. AlphaEvolve's wording is "pack n disjoint circles inside a unit square" to maximise the sum of radii. Its reference for prior state of the art is Erich Friedman's packing page. [opened: AlphaEvolve results notebook, section B.12]

**Score.** sum r_i if feasible, else 0. Report it as sum / best_known.

**Checker.** O(n^2) and pure Python, so it is trivial: 325 pairs for n=26, 496 for n=32.

**AlphaEvolve's checker has no tolerance.** It runs `assert center_distance >= radii_sum` and `0 <= min(x,y) - r and max(x,y) + r <= 1`, using np.sqrt. [opened: notebook B.12]

### Values

| Instance | Previous SOTA | AlphaEvolve | Later best | Source |
|---|---|---|---|---|
| square, n=26 | 2.634 [opened] | 2.635 [opened]; 2.6358627564136983 [snippet, CodeEvolve]; 2.63586275 [snippet, FICO blog]; CodeEvolve table: 2.63586 [opened] | **2.635983** | see the list below |
| square, n=32 | 2.936 [opened] | 2.937 [opened]; 2.93794 [opened, CodeEvolve table and arXiv 2601.05943] | **2.93957** | see the list below |
| rectangle of perimeter 4, n=21 | 2.364 [opened] | 2.365 [opened] | none found | |
| rectangle of perimeter 4, n=26 / 27 | 2.638 / 2.687 (Friedman) [opened] | n/a | 2.63930 / 2.69015, FICO Xpress + SCIP [opened] | |

Later results for n=26:
- ShinkaEvolve: 2.635983099011548 under OpenEvolve's 1e-6-slack verifier. That becomes 2.6359828390115476 after shrinking every radius by 1e-8 for exact verification. Rerun under AlphaEvolve's exact checker it gives 2.63597770931127. [opened, arXiv 2509.19349]
- CodeEvolve (Qwen3-Coder-30B): 2.63598 [opened, arXiv 2510.14150].
- ThetaEvolve: 2.63598 [opened, via the CodeEvolve table].
- EvoDuet: 2.635983084918461 [snippet, arXiv 2609.40340].
- FM Agent: 2.635974 [snippet].
- FICO Xpress blog: 2.63591551 [snippet].
- OpenEvolve reproduction: 2.634292402141039 [snippet, OpenEvolve PR #7].

Later results for n=32:
- FICO Xpress + SCIP: 2.93957, floored to 5 digits, "verified using the validation code in the AlphaEvolve repository", no tolerance stated [opened, arXiv 2601.05943v2].
- CodeEvolve: 2.93956 in Table 1 and 2.93957 in Table 2 [opened].
- "AlphaEvolve V2": 2.939572 [snippet, arXiv 2601.16175].

**Tolerance.**
- AlphaEvolve uses exact comparisons with no tolerance.
- OpenEvolve and ShinkaEvolve use 1e-6 slack.
- The slack is worth about n x 1e-8 to 1e-6 in score. This is the same order as the differences between the "records" above. Fix the tolerance in the checker, preferably exact, and state it in the brief.

**Upper bound.** I found none. arXiv 2601.05943 explicitly declines to discuss dual bounds. No global-optimality proof for n=26 or n=32 is known to me.

**Samples needed.**
- ShinkaEvolve: about 150 samples, generations or evaluations; it says "fewer than 150 program evaluations" [opened].
- CodeEvolve: about 900 model calls (about $6) with Qwen3-Coder-30B, about 400 calls with Gemini 2.5. Epochs were 250 for n=26 and 100 for n=32, with 10 islands [opened].
- AlphaEvolve and OpenEvolve: I could not find a sample count.

**Hardness.**
- It is **saturated**. At least 4 independent LLM systems converge on 2.63598 for n=26.
- Off-the-shelf global NLP solvers (Xpress, SCIP) hit 2.93957 for n=32 "within seconds or minutes" [opened].
- Under our constraints, the difficulty comes mostly from having no scipy: agents must hand-write penalty or augmented-Lagrangian gradient descent, or LP for the radii given fixed centres.

**Approach families.** Multistart and basin hopping with SLSQP-type constrained NLP; an LP over radii for fixed centres; a global MINLP or NLP solver; structured or lattice initialisation followed by local refinement.

**Memorisation risk.**
- Medium-high for the method: circle packing is OpenEvolve's flagship example, and "SLSQP multistart gets 2.635" is all over GitHub.
- Low for the coordinates: 78 or 96 floats.
- The model will probably know the target value.

---

## B. Equal circles in a unit square (Packomania csq) = n points maximising the minimum pairwise distance

**Statement for the agent brief.** Place n points in [0,1]^2 to maximise m = min_{i<j} |p_i - p_j|.

**Equivalence.** This is the same as packing n equal circles of maximal radius r in the unit square:
- r = m / (2(1+m))
- m = 2r / (1 - 2r)

I derived this conversion and checked it against the table: n=25 gives r=0.1, m=0.25; n=36 gives r=1/12, m=0.2; n=20 is consistent to 9+ digits. Packomania states the distance is "the greatest distance among the points" and links an "equiv" page I did not open.

**Score.** m (no feasibility issue except clamping into the box). Per n, score_n = m / m_record. This formulation has **no overlap tolerance to exploit**: the checker clamps to [0,1] and computes the minimum distance.

**Checker.** O(n^2) and pure Python: 1,770 pairs at n=60, so microseconds to milliseconds.

**Best-known values** [opened: packomania.com/csq/csq.html; values as transcribed by the fetch tool]. The parenthesised number is Packomania's reference index; the reference list was not readable.

| n | radius | distance m | proven? (ref) |
|---|---|---|---|
| 20 | 0.111382347512 | 0.286611652352 | yes (10) |
| 21 | 0.106860212352 | 0.271812255359 | yes (13) |
| 22 | 0.105665296757 | 0.267958401551 | yes (13) |
| 23 | 0.102802323380 | 0.258819045103 | yes (13) |
| 24 | 0.101381800432 | 0.254333095030 | yes (13) |
| 25 | 0.100000000000 | 0.250000000000 | yes (7) |
| 26 | 0.096362339010 | 0.238734757241 | yes (13) |
| 27 | 0.095420001748 | 0.235849528301 | yes (13) |
| 28 | 0.093672833833 | 0.230535493643 | yes (17) |
| 29 | 0.092463144040 | 0.226882900744 | yes (18) |
| 30 | 0.091671057986 | 0.224502964531 | yes (18) |
| 31 | 0.089338333351 | 0.217547291619 | no (11) |
| 32 | 0.087858157088 | 0.213174562590 | no (14) |
| 33 | 0.087230014136 | 0.211328384143 | no (11) |
| 34 | 0.085270344351 | 0.205604646760 | no (11) |
| 35 | 0.084290712122 | 0.202763600863 | no (11) |
| 36 | 0.083333333333 | 0.200000000000 | yes (8) |
| 37 | 0.082089766429 | 0.196429184630 | no (14) |
| 38 | 0.081709776125 | 0.195342304127 | no (11) |
| 39 | 0.081367527047 | 0.194365063162 | no (4) |
| 40 | 0.079186752517 | 0.188175522018 | no (11) |
| 41 | 0.078450210117 | 0.186099511848 | no (11) |
| 42 | 0.077801502898 | 0.184277072117 | no (4) |
| 43 | 0.076339810580 | 0.180191135457 | no (11) |
| 44 | 0.075781986018 | 0.178639245671 | no (11) |
| 45 | 0.074727343687 | 0.175716314176 | no (11) |
| 46 | 0.074272199909 | 0.174459360872 | no (11) |
| 47 | 0.073113151271 | 0.171270563823 | no (22) |
| 48 | 0.072432291280 | 0.169405429370 | no (14) |
| 49 | 0.071692681704 | 0.167386076868 | no (11) |
| 50 | 0.071377103865 | 0.166526577344 | no (14) |
| 51 | 0.071043138116 | 0.165618374313 | no (11) |
| 52 | 0.070957693073 | 0.165386237970 | no (4) |
| 53 | 0.069947252562 | 0.162648077425 | no (19) |
| 54 | 0.068645540105 | 0.159139516307 | no (11) |
| 55 | 0.068055360559 | 0.157555747530 | no (11) |
| 56 | 0.067532596322 | 0.156156500462 | no (11) |
| 57 | 0.067004873106 | 0.154747406944 | no (22) |
| 58 | 0.066232983746 | 0.152692531391 | no (22) |
| 59 | 0.065807496904 | 0.151562950614 | no (19) |
| 60 | 0.065030412648 | 0.149505654049 | no (11) |

Before relying on these to 12 digits, re-pull the radius column programmatically (for example by downloading the csq.html table with curl) and recompute m. The summariser transcribed them, and a single digit slip is possible.

**Proofs** [memory, not verified tonight; Packomania's reference list was beyond the readable range]:
- n <= 27: Nurmela and Östergård (1997), computer-assisted.
- n = 28, 29, 30: Markót and Csendes (interval branch-and-bound, 2005 onward).
- n = 36: Kirchner and Wengerodt (1987).
- n = 25: Wengerodt (1983).

Packomania itself marks exactly n = 20-30 and n = 36 as proven in this range [opened]. In particular, n = 49 is NOT marked as proven.

**Hardness.**
- Optimality is proven only up to 30 (plus 36) after decades of work.
- Records for n in 31-60 come from many different papers (11+ distinct reference indices), which indicates sustained effort.
- I did **not** find, or search for, a published "number of random starts needed" statement [not verified]. My memory is that Addis, Locatelli and Schoen (2008, monotonic basin hopping) and Huang and Ye (quasi-physical methods) report that plain multistart fails to hit records for n roughly above 40 and that specialised perturbation moves are needed. Unverified.
- In pure Python within 30 CPU-s, a hand-written local optimiser on 2n = 60-120 variables gets perhaps tens to hundreds of local solves. Matching records to 1e-9 for n >= 40 in a single run is unlikely, so there is real headroom. Ties at ~1e-12 need a decimal-tolerance rule.

**Approach families.**
- Lattice and hexagonal constructions with defects.
- Lubachevsky-Stillinger / billiards compression.
- Penalty or energy smoothing (repulsion with exponent -> infinity) plus gradient.
- Basin hopping and population basin hopping.
- Max-min solved as an LP or NLP in active-set form (maximise t subject to |p_i - p_j|^2 >= t for near pairs).
- Interval methods (for proofs).

**Memorisation risk.**
- Low for coordinates; possibly the n = 25 and 36 lattice values and some record digits.
- The model cannot reproduce 100 coordinates from memory.
- Hide the record values from the brief if you want to avoid anchoring; you can still score against them.

**Design caveat for a colony comparison.** If programs may embed or read the current best coordinates (leaderboard), progress becomes mostly "polish the leader's configuration". This is a legitimate organisational advantage, but you should decide whether it is the effect you want to measure.

---

## C. Heilbronn-type problems and the max/min distance ratio (AlphaEvolve appendix B.8-B.10)

All values in this section are [opened: AlphaEvolve results notebook] unless marked otherwise.

**Heilbronn for triangles (B.9).** Find n points on or inside a triangle of unit area so that the smallest triangle formed by any three points has maximal area.

| n | Previous best | AlphaEvolve |
|---|---|---|
| 11 | 0.036 | "larger than 0.0365" |

**Heilbronn for convex regions (B.10).** n points; the smallest triangle area is divided by the area of the convex hull. That definition is [memory]: the notebook text gave only the values.

| n | Previous best | AlphaEvolve |
|---|---|---|
| 13 | 0.0306 | 0.0309 |
| 14 | 0.0277 | 0.0278 |

**Max/min distance ratio (B.8).** n points in R^d minimising (max pairwise distance / min pairwise distance)^2. The values are squared.

| Instance | Previous best | AlphaEvolve | Later, FICO Xpress + SCIP |
|---|---|---|---|
| 2D, n=16 | 12.89 | 12.889266112 | 12.88924 [opened, arXiv 2601.05943] |
| 3D, n=14 | 4.168 | 4.165849767 | 4.16578 [opened] |

The same solvers also improved Friedman's 2D records [opened]:

| n | Friedman | Solvers |
|---|---|---|
| 21 | 17.776 | 17.77499 |
| 22 | 19.055 | 19.05398 |
| 29 (Audet et al.) | 25.929 | 25.92460 |

**Checker.** Cheap: O(n^3) triangles = 364 for n=14; the convex hull is easy in pure Python.

**AlphaEvolve's Heilbronn checker.** It uses exact `assert`s with no tolerance.

**Hardness.**
- Records are given only to 3-4 digits, so "room left" is ill-defined.
- Global NLP solvers improve the ratio problem within minutes.
- There are few instance sizes with published values.

**Memorisation risk.** Low.

**Verdict.** Weaker than B on every axis except novelty.

---

## D. Online bin packing heuristics (FunSearch, EoH, ReEvo)

**FunSearch, Nature 2023** [opened: PMC10794145]
- Datasets: OR1-OR4 (OR-Library) and Weibull 5k, 10k, 100k.
- Lower bound: **L2 bound (Martello and Toth)**.
- Metric: fraction of excess bins.
- For OR, the heuristic was evolved on generated instances the size of OR1, then tested on OR1-OR4.
- Total samples across the paper: about 10^6. No bin-packing-specific count is given.
- Instance details are in Supplementary Appendix E.4 (not opened).

| | OR1 | OR2 | OR3 | OR4 | W5k | W10k | W100k |
|---|---|---|---|---|---|---|---|
| First fit | 6.42 | 6.45 | 5.74 | 5.23 | 4.23 | 4.20 | 4.00 |
| Best fit | 5.81 | 6.06 | 5.37 | 4.94 | 3.98 | 3.90 | 3.79 |
| FunSearch | 5.30 | 4.19 | 3.11 | 2.47 | 0.68 | 0.32 | 0.03 |

**Weibull generator** [opened: ReEvo `problems/bpp_online/gen_inst.py`, a reimplementation, not FunSearch's own supplement]
- Item sizes: `round(min(weibull(shape=3) * 45, 100))`, cast to int.
- Capacity: 100.
- Item counts: 5,000 (train, val, test-5k); 10,000 (test-10k); 100,000 (test-100k).
- Instance counts: 5, 5, 5, 1.
- No seed is set.
- ReEvo's code computes the **L1** bound, ceil(sum/C), whereas FunSearch's paper says L2.
- Stdlib equivalent: `random.Random(seed).weibullvariate(45, 3)` (alpha = scale, beta = shape) [memory on the stdlib signature].
- Rounding can produce size-0 items with probability about 1.4e-6, which is negligible.

**EoH (arXiv 2401.02051)** [opened]
- Evolved on 5 Weibull 5k instances with C = 100.
- Tested on 5 random instances per set: 1k, 5k and 10k items x C in {100, 500}.
- Lower bound "as in Martello and Toth (1990)".
- About 2,000 LLM queries per EoH run, versus about 1M for FunSearch.

Gap to the lower bound, %:

| Method | 1k_C100 | 5k_C100 | 10k_C100 | 1k_C500 | 5k_C500 | 10k_C500 |
|---|---|---|---|---|---|---|
| First fit | 5.32 | 4.40 | 4.44 | 4.97 | 4.27 | 4.28 |
| Best fit | 4.87 | 4.08 | 4.09 | 4.50 | 3.91 | 3.95 |
| FunSearch | 3.78 | 0.80 | 0.33 | 6.75 | 1.47 | 0.74 |
| EoH | 2.24 | 0.80 | 0.61 | 2.13 | 0.78 | 0.61 |

The FunSearch row here (0.80 on 5k) differs from FunSearch's own 0.68 because the instances are different random draws.

**arXiv 2407.10873** (Zhang, Liu, Lin, Wang, Lu, Zhang; "Understanding the Importance of Evolutionary Search in Automated Heuristic Design with LLMs") [opened]
- Setup: OR = 20 instances x 250 items, sizes in [20,100], C = 150; Weibull = 5 instances x 5k items, C = 100.
- Methods compared: RandSample, FunSearch, EoH, ReEvo and the greedy single-parent (1+1)-EPS.
- Budget: 10,000 evaluations, 5 runs.
- Metric: Δd, the gap to the best-known.
- **Finding:** (1+1)-EPS "shows competitive performance, except in the OBP (Weibull) problem".

Weibull, mean Δd (top-1 heuristic):

| Method | Mean Δd |
|---|---|
| (1+1)-EPS | about 0.67-0.89 % (1.56 % with GPT-3.5) |
| FunSearch | about 0.63-0.77 % |
| EoH | about 0.67-0.75 % |

On OR, (1+1)-EPS was competitive or better: for example 5.92 vs EoH 6.61 with GPT-4.

**So on bin packing (Weibull) specifically, population methods beat the greedy single-parent loop. This is the one problem in that study where search organisation visibly mattered.**

**Fit to our constraints.**
- Generator and checker are pure Python.
- Runtime is the issue. A Weibull 5k instance needs about 2,000 bins (mean item about 40.2); per-item scoring over all bins is about 10M priority calls per instance, x5 instances. That is too slow in pure Python in 30 s. 1k-item instances fit, and EoH 1k_C100 numbers exist.
- No exact-instance best-known value exists. The lower bound is a floor that is not attainable online, so "room left" is unknown.
- Scale caveat: FunSearch's 0.03 % at 100k suggests the remaining gap at 1k-5k is mostly finite-size.

**Memorisation risk.** High. FunSearch's evolved heuristic and the EoH/ReEvo heuristics are widely published code.

---

## E. Polyomino packing (Frontier-CS)

**arXiv 2609.21032** (Park, Kontonis, Garg, Krishnamurthy, Papailiopoulos; "Scaling Discovery through Test-Time Communication", 17 Sep 2026) [opened]
- Task: write a **C++17** program that packs rotated and reflected polyominoes into a minimum-area rectangle.
- Scoring: a separate scorer runs **70 hidden test cases** and returns partial credit in [0,1]; the score is the mean reward (packed-cell density). The evaluator has a 2-second limit per instance. One instance detailed in the paper has 172 pieces and 1,654 cells.
- Prior best: 0.894 ("Qu et al. 2026", four Claude Opus 4.6 agents).

| Setup | Score |
|---|---|
| Solo Sonnet 4.6, 3 h, best of 60 | 0.883 |
| Independent best@k | 0.893 |
| Team@3 Sonnet 4.6, 3 h | **0.945** |
| Team@4 Opus, 72 h | 0.922 |
| Team@4 Sonnet, 72 h | 0.910 |

**CORAL, arXiv 2604.01658** [opened]
- Frontier-CS, "one of the hardest among all 172 problems".
- Metric: coverage %.
- Previous SOTA listed as 87.0.

| Setup | Coverage % |
|---|---|
| Single-attempt Opus 4.6 | 56.0 |
| Single-agent CORAL | 80.2 |
| Independent best-of-4 | 80.8 |
| 4-agent CORAL | 84.2 |
| 4-agent CORAL with web search | 89.4 (this is the 0.894 cited above) |

**Fit.** **Fails hard constraint 1.** The instances are hidden and must be downloaded from Frontier-CS, the reference implementation language is C++, and checker cost is not stated.

**Relevance.** Both papers report communicating or organised agents beating independent best-of-k on this task. That is directly relevant prior evidence, but we cannot reproduce the setup under our constraints.

---

## F. Quick notes

**LABS (low-autocorrelation binary sequences).**
- Energy E = sum_{k=1}^{N-1} C_k^2, where C_k = sum_i s_i s_{i+k}. This is O(N^2) and pure Python.
- Exact optima are known to N=66 via branch and bound with roughly 2^(N/2) work (Packebusch and Mertens 2016, arXiv 1512.02475) [snippet]. The proofs for 61-66 took about 20 years [snippet, arXiv 2011.00068].
- Small N is solved by exhaustive search. N in roughly 100-300 is open-ended with memetic/tabu records, but those records were not verified tonight.
- Plausible backup, but the records beyond 66 need sourcing.

**Thomson problem.**
- Best-known energies are tabulated (Wikipedia) [memory, not opened].
- Small n (< ~100) is solved easily by multistart gradient descent.
- Large n has many minima, but the energy+gradient is O(n^2), so pure Python gives about 100-300 iterations in 30 s at n of about 400. Poor fit.

---

## Facts I could not verify

- Packomania reference names and years for the proofs (n <= 30, n = 36) [memory]. The "equiv" page explaining the r-m relation was not opened; I derived and spot-checked the formula myself.
- Any published statement of how many random starts multistart needs on Packomania instances.
- AlphaEvolve's own sample count for circle packing; OpenEvolve's sample count.
- AlphaEvolve's n=26 value beyond 3 decimals from a primary source. 2.6358627564136983 and 2.63586275 are [snippet]; 2.63586 is [opened, CodeEvolve table].
- Any upper bound on sum of radii for n = 26 or 32.
- FICO's 2.63591551 for n=26 [snippet]; "AlphaEvolve V2" 2.939572 [snippet]; EvoDuet 2.635983084918461 [snippet].
- FunSearch's own Weibull generator (Supplementary E.4). The parameters above come from ReEvo's reimplementation, and that code uses L1 while FunSearch's paper says L2.
- Heilbronn records beyond 3-4 digits; the exact convex-region normalisation.
- LABS records for N > 66; Thomson energies.
