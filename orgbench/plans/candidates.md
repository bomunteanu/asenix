# Candidate problems for the leaderboard test

Written 2026-11-26 at 01:37, while the Workshop replicate test was running and before any of its scores had been read (I had looked only at how many sessions had finished).

## What the problem has to be

Hard constraints, from the hardware and from the need for an honest yardstick. This machine has 12 cores and a Docker sandbox with 8 GB; the only approved sandbox image is `python:3.12-slim`; there is no GPU and nothing may be downloaded.

1. **Cheap and exact.** The answer is checked exactly by a short plain-Python checker, and an agent's program can do useful work in plain Python within about 20 CPU-seconds and 1 GB, with no network and no data files.
2. **A published best.** A best-known value exists for the exact instance we run, with a source, so the room left is known.
3. **Not solved in one sitting.**

Soft preferences: more than one family of approaches; several sizes with known values; a low chance that a language model simply remembers the answer.

## Candidates considered

Facts and sources are in `research_notes/Candidate open problems/candidates.md` (an Opus researcher's notes; I checked its 41-row record table against the formula linking its two columns, and every row agrees to 11 digits).

| Candidate | Verdict | Why |
|---|---|---|
| **Spread points:** place n points in the unit square so the two closest are as far apart as possible (the "equal circles in a square" records kept by E. Specht) | **finalist** | Exact one-line check with nothing to argue about; best-known values to 12 digits for every n from 20 to 60, proven optimal only up to 30 and at 36; nobody can recite 100 coordinates |
| Circles of any size in a square, largest sum of radii, n = 26 or 32 (AlphaEvolve's problem) | rejected | Saturated: several independent systems already sit at 2.63598, and solvers reach the n = 32 record in minutes; the model is likely to know the method and the target; an overlap tolerance has to be argued about |
| Online bin packing on random instances (FunSearch's problem) | **finalist for the noisy case only** | No published best for an exact instance (instances are unseeded), and the published size is too slow in plain Python. But it is the one problem where a published study found plain keep-the-best losing to population methods |
| Heilbronn triangles, distance-ratio problem (AlphaEvolve) | rejected | Records known to 3 or 4 digits only, few sizes, improved by solvers in minutes |
| Low-autocorrelation binary sequences | backup | Exact optima known up to length 66; a plausible second problem later |
| Thomson problem | rejected | Small sizes are easy for restarts, large ones too slow in plain Python |
| Polyomino packing (used by two 2026 agent papers) | rejected | Needs C++ and hidden test cases we cannot reproduce |

## Which finalist is run

By the rule fixed in `plans/replicates.md` before the Workshop result:

1. Lock-in on the Workshop: **spread points** (exact score, no noise), to see whether lock-in appears without noise.
2. No lock-in but a luck signature: **online bin packing** on 1,000-item instances, scored against the lower bound, where the choice of what to trust is the lever.
3. Otherwise: **spread points**, as the strongest attempt to make a leaderboard break.

Spread points is built now, in parallel, because two of the three branches lead to it. Bin packing is built only if branch 2 is reached.

A caution written in advance: spread points is a problem with many separate good arrangements, which is exactly where theory and the human experiments predict a leaderboard locks in. A break there would confirm that the mechanism applies to these agents. It would not show that leaderboards break in general. The outcome that would surprise me, no break, is the more informative one.

## Which size of spread points

Fixed before any calibration run:

1. A plain reference optimiser, fixed in advance and not shown to agents (repulsion-energy descent from random starts, 20 CPU-seconds, plain Python), is run 10 times at each of n = 40, 45, 50, 55, 60.
2. The size used is the smallest n at which it reaches 99.5% of the best-known distance in fewer than 1 of its 10 runs. If it does so at every size, n = 60 is used and the risk of an easy ceiling is flagged.
3. **Pilot with real agents:** four agents working alone at that size. Admission: all four use the lab properly and return valid arrangements, and none reaches 99.9% of the best-known distance. If one does, the next larger size in the list is piloted (at most two moves). If the pilot passes and nothing about the task changes afterwards, its four agents count toward the pool of agents working alone.

## Note added 2026-11-26 at 02:03: calibration and the size chosen

The reference optimiser ran 10 times at each size, in the sandbox, 20 CPU-seconds per run (before any Workshop score was read and before any agent session on this problem):

| n | its best per run, % of the record | runs reaching 99.5% |
|---|---|---|
| 40 | 98.22 to 98.77 | 0 of 10 |
| 45 | 98.86 to 99.02 | 0 of 10 |
| 50 | 98.73 to 98.78 | 0 of 10 |
| 55 | 98.05 to 98.46 | 0 of 10 |
| 60 | 98.38 to 98.84 | 0 of 10 |

By the rule above the size is **n = 40** (record 0.188175522018, unproven). A plain search lands 1.2 to 1.8 short of the record at every size, so there is room above what a plain search finds.

Two changes I made to the task after reviewing the builder's code, before any agent session: a run that the lab gives up on the clock before it has used its CPU time (a busy machine) is refunded and not scored as a failure; and sizes whose best arrangement is proven (20 to 30, and 36) are refused, because the brief tells agents the best is unknown.

## Note added 2026-11-26 at 02:25: the pilot at n = 40 failed admission

Four agents alone, about 2 to 7 minutes and $0.21 to $0.57 each, no errors. Their best arrangements were 0.23, 0.26, 0.0003 and 0.0002 percent short of the record: two of the four reached the published record to five digits, one of them with its fourth program. The admission test (none within 0.1 percent) fails, so n = 40 is too easy and by the rule the next size, **n = 45**, is piloted. These four agents are not used in the main test.

What it shows: the agents are far better at this than the plain reference search, which never got within 1.2 percent. The calibration rule was too weak a guard on its own; the pilot rule caught it.

Also found: one agent's hand-over was refused by the shell's permission check because of characters in its note, and the agent stopped without handing over. I counted this across all runs so far: 7 of 164 sessions had a hand-over refused (none in the Workshop replicate boards). It hits every arm alike and does not affect this study's measure (the best arrangement any submission returned), so the wording is left unchanged tonight. A later fix is to let the note be read from a file.

## Note added 2026-11-26 at 02:27, before the n = 45 pilot's result: what happens if the larger sizes fail too

The rule above allows two moves: n = 45, then n = 50. Declared now, in advance: if both fail, n = 60 (the largest size with a verified record) is piloted once more. If that fails as well, spread points is too easy for these agents at every size I have a verified record for. Then no main test is run on it, that is reported as the result, and the night's remaining budget goes to the Workshop, where the break was found: the control workshop as planned, then the same replicate test (six boards, twelve alone, one long agent) on a third workshop, `world3`.

## Note added 2026-11-26 at 02:41: the pilots at n = 45 and n = 50 failed admission as well

Shortfall of each of four agents alone, in percent of the record:

| n | the four agents | within 0.1 | verdict |
|---|---|---|---|
| 40 | 0.23, 0.26, 0.0003, 0.0002 | 2 | fails |
| 45 | 0.13, 0.008, 0.0001, 0.0000 | 3 | fails |
| 50 | 0.30, 0.13, 0.036, 0.0017 | 2 | fails |

At 45 two agents were within 0.01 percent with their first or second program. The programs are real searches, not remembered answers: random starts, pushing apart any two points closer than a target distance set just above the published record, then tightening the target. Two agents working separately wrote nearly the same program. At 50 it is visibly harder (7 to 15 programs, two agents left 0.13 and 0.30 short), but one agent still reached the record.

The n = 60 pilot, declared in advance as the last try, was started at 02:41.

## Note added 2026-11-26 at 02:47: the n = 60 pilot failed admission; spread points is too easy

At 60 points the four agents alone ended 0.81, 0.20, 0.10 and 0.0001 percent short: one reached the record with its fourth program. So at every size with a verified record, a single agent has roughly a one in four to three in four chance of reaching the published record within a few minutes (8 of 16 agents across the four pilots came within 0.1 percent). Twelve agents working alone would then reach it almost surely, and a problem that agents alone solve cannot show a leaderboard breaking.

By the rule declared at 02:27, **no main test is run on spread points**, and that is the result for this candidate: it fails as a testbed because it is too easy, not because of anything about leaderboards. The task stays in the benchmark's code but should not be used at these sizes. The remaining budget goes to the Workshop: the control workshop, then the replicate test on `world3`.

What this adds to the picture: for the second time (after the hidden-machine tasks) a problem looked hard on paper and one agent solved it. A testbed for colonies has to be measured against what a single agent does, with real agents, before anything is built on it. The pilot rule did that for $7.

## Note added 2026-11-26 at 02:48: a probe at larger sizes, for the morning's decision only

Not part of any test and not a way back to a main test tonight; the rule above stands. The open question for choosing a testbed is whether the same problem at a larger size is beyond a single agent. Records for larger sizes were read from the same table and checked the same way (both columns agree). After the Workshop runs finish, four agents alone are run at each of **n = 100** and **n = 150**, with the same admission reading as the pilots: does any single agent come within 0.1 percent of the record? Eight sessions, about $5. Whatever the answer, it is reported and nothing further is run on spread points tonight.

My guess, written before the probe: at 100 no agent comes within 0.1 percent and they end 0.3 to 1.5 short; at 150 they end further off, and the 20 CPU-seconds start to bind.

## Note added 2026-11-26 at 04:54: the probe at n = 100 and n = 150

Eight sessions, $4.74. Read the same way as the pilots.

| Points | Each agent's best shortfall from the record (%) | Within 0.1% |
|---|---|---|
| 100 | 0.44, 0.36, 0.052, 0.048 | 2 of 4 |
| 150 | 0.73, 0.66, 0.63, 0.032 | 1 of 4 |

By the admission reading both sizes fail: a single agent comes within a tenth of a percent of the published record in three to eight minutes. My guess was wrong at both sizes; I had said nobody would come within 0.1 percent at 100.

One difference from the smaller sizes: nobody matched the record itself. The closest were 0.048 percent short at 100 and 0.032 percent short at 150, where at 40 to 60 points the best agents were 0.0000 to 0.002 percent short. That leaves a sliver of room at large sizes, far too small to measure organizations by.

As declared, nothing further is run on spread points. Over the six sizes tried (40, 45, 50, 60, 100, 150), 11 of 24 single agents came within 0.1 percent of the record. Totals for this problem tonight: 24 sessions, $11.46.
