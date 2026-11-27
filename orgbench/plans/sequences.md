# Does a leaderboard break on a real open problem? Low-autocorrelation sequences

Written 2026-11-26 at 10:25, while the task was still being built, before it could be run and before any agent session on it. Nothing below may change after the first session of the main test; anything learned later goes in a dated note at the end.

## Why this problem, and why now

The instruction was to run the Workshop and then a real candidate problem. The first candidate, spread points, was too easy for one agent at every size (`plans/candidates.md`), and I stopped there and went back to the Workshop. That was the wrong call. This is the next candidate on the list written that night, the one marked "backup".

**The problem.** A sequence of N values, each +1 or -1. For each shift k, C_k is the sum of the products of values k places apart; the energy is the sum of the squares of the C_k; lower is better. The usual figure is the merit factor, N squared over twice the energy; higher is better. It is a classic open problem (the low-autocorrelation binary sequence problem): the best sequence is proven only up to length 66, and records at longer lengths are still being broken, the ones used here in 2025 and 2022.

**Why it fits.**
- **Exact and cheap.** The energy is a whole number computed in a few lines. No hidden test set, no noise in the score.
- **A published best, checked.** I decoded the 23 published record sequences I use as yardsticks and recomputed their energies; all 23 match the published values. The task's tests repeat that check.
- **Not solvable in one sitting.** The records came from searches on graphics cards and clusters. An agent's program gets 20 CPU-seconds of plain Python.
- **More than one line of attack.** Search methods (tabu, annealing, restarts), number-theoretic constructions, restricting to symmetric sequences, and plain speed of the program.

Sizes with a checked record: **109** (record energy 658, merit factor 9.03, Zhang et al. 2025, arXiv 2504.00987) and **199** (record energy 2187, merit factor 9.05, the sokolskew solver, arXiv 2210.15962). Both are odd primes, so every known line of attack applies.

## Which size, and a start no matter what

Four agents alone at each of 109 and 199, run together (8 sessions). At each size I read two things:

- **It works:** all four use the lab properly and return valid sequences.
- **Too easy:** any of the four ends within 5 percent of the record merit factor.

The main test runs at **109** if it works there and is not too easy. Otherwise it runs at **199**. If 199 is also too easy, the main test still runs at 199 and the test's own void rule decides whether it can give a verdict. There is no branch in which no main test runs. If the pilot shows a fault in the task or the lab, I fix it, say so in a dated note, and pilot once more; agents from before a fix are not counted. If the pilot passes and nothing about the task changes afterwards, its four agents at the chosen size count toward the pool of agents alone.

## The test

The same test as written for the first candidate in `plans/points.md` on 2026-11-26 at 01:38, before any result on any candidate. Only the score's definition is changed to fit this problem.

**Score.** The lab keeps the sequence a submission returned and computes its energy once. Everything is reported as **shortfall**: how far the colony's best sequence is below the record merit factor, in percent of the record. Smaller is better; zero matches the record; negative would be a new record. Two shortfalls are equal only when the energies are equal.

**Colonies.** All with `claude-sonnet-5-5`, 15 submissions and 20 CPU-seconds per run for each session unit.

| Arm | What | Sessions |
|---|---|---|
| Long boards | four leaderboard colonies (`open_board`) of 24 agents: six rounds of four | 96 |
| Short boards | four leaderboard colonies of 12 agents: three rounds of four | 48 |
| Alone | 24 agents with no contact (`independent`), the four pilot agents among them if the pilot passed | 24 |
| One long agent | two single agents with twelve sessions' budget each (`solo_long`) | 2 |

170 sessions. Agents are not told how many others there are or how many rounds, so a long board after its third round is a short board: that gives eight independent boards at the 12-agent mark.

**Void test (easy ceiling).** If at least half of the eight boards have matched the record at the 12-agent mark, the problem is too easy at this size, the test gives no verdict, and a larger size is needed.

**Q1. Does a fresh start beat continuing?** For each long board j: c_j is what its agents 13 to 24 gained (its shortfall at 12 agents minus at 24). r_j is what a second, fresh board of twelve would have gained in expectation: its shortfall at 12 agents minus the average, over the other seven boards' 12-agent results, of the better of the two.
- **RESTART WINS** if r_j exceeds c_j for all four long boards.
- **CONTINUING WINS** if c_j exceeds r_j for all four.
- Otherwise **MIXED**.

**Q2. Is a board worth more than its agents working alone?** From the 24 agents alone, E_12 is the expected shortfall of the best of twelve drawn at random (computed exactly). Compare with the median shortfall of the eight boards at the 12-agent mark.
- **MORE THAN ITS PARTS** if the median board is below E_12.
- **LESS THAN ITS PARTS** if above.
Also reported: the number k of agents alone whose expected best matches the median board (a board of twelve is "worth k"), and the same for the long boards against the best of 24.

**Q3. Do identical boards end in different places?** Reported without a verdict: the eight shortfalls at the 12-agent mark, their range, how many distinct sequences they ended in (counting mirror images and sign changes as the same), and the median gain from agents 5 to 12. A range larger than twice that gain is the mark of where-you-end-depends-on-how-you-started.

**Q4. One agent with the same work.** Reported without a verdict (two agents only): their shortfalls beside the boards' at the 12-agent mark.

**Overall.**
- **THE LEADERBOARD BREAKS** on this problem if restart wins (Q1) or a board is less than its parts (Q2).
- **IT DOES NOT BREAK** if continuing wins and a board is more than its parts.
- Anything else is **UNDECIDED**.

With four long boards, a unanimous Q1 result has a 1 in 16 chance of arising if the two options were equally good. That is the strength of evidence this test can give, and no more.

**Also reported, without a verdict:** how many programs each agent ran by round, since on the Workshop later agents ran a quarter as many as the first four.

## Order of running

The four short boards, the agents alone and the two long agents run first. If all four short boards have matched the record, the void rule is already met and the long boards are not run. Otherwise the long boards run and everything is read as written above.

## Validity

Every colony's best sequence is re-checked from the stored sequence. A session that ends in an error or a time-out, or never uses the lab, makes its colony invalid: the colony is rerun from scratch once and the failed one kept aside; if the rerun fails too, both are reported and the first is used. A session that submitted programs but ended without handing over is reported and not rerun, because the measure is the best sequence any submission returned, and a hand-over does not enter it.

## Two changes to the framework, made before any session of this test

Three Workshop sessions ended early last night because the agent started a submission in the background and then stopped to wait, which ends a session. From now on:
- the agent program is started with its background runs switched off (`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`);
- the tool text every agent reads has one more sentence: "Run each command in the foreground and wait for its answer before you do anything else: your session ends the moment you stop, and a command still running then is lost."

Nothing else in the text agents read is changed from last night. In particular it still allows an agent to hand over before its submissions are used up, as on the Workshop.

## Predictions

Guesses, written before the pilot. I have been wrong about difficulty twice on these problems.

- **Pilot.** At 109 the four agents alone end 15 to 30 percent short of the record merit factor, none within 5. At 199 they end 22 to 38 short. So the main test runs at 109.
- **Boards of twelve** end 10 to 25 short, and not at the same sequence.
- **Q1.** A fresh start beats continuing for at least three of the four long boards.
- **Q2.** The median board of twelve is worth more than twelve agents alone, because a board passes on its fastest program and the agents alone cannot. On the Workshop, boards beat twelve alone in 11 of 18 cases.
- **Q4.** The long agents do at least as well as the median board of twelve.
- **Overall.** "Breaks" if Q1 is unanimous, otherwise "undecided". I put it at about even.
- **Effort.** Later agents again run far fewer programs than the first four.

## What the result is for

It says whether a leaderboard breaks on a real open problem with an exact score, where the Workshop's noise cannot be the reason. And it gives the two baselines any better environment has to beat on such a problem: the leaderboard itself, and separate fresh boards.

## Size

170 sessions and the 8 pilot sessions (4 of them counted in the 170). At last night's rate on a problem of this kind, about $0.50 a session, that is roughly $85 on the meter and three to four hours.

## Note added 2026-11-26 at 10:40: the pilot, and the size chosen

Eight sessions, 10:31 to 10:39, $3.94 on the meter. The task's code was finished at 10:26 and no file an agent sees changed after that. All 93 tests of the benchmark pass (76 from before, 17 new).

| Length | Each agent's best shortfall from the record (%) | Within 5 | It works |
|---|---|---|---|
| 109 | 16.7, 20.7, 23.0, 27.1 | 0 of 4 | yes |
| 199 | 27.4, 31.6, 31.6, 31.6 | 0 of 4 | yes |

By the rule the main test runs at **109**. My guesses for the pilot held (15 to 30 short at 109, 22 to 38 at 199). For scale: my own plain search, 20 CPU-seconds of plain Python, ended 39 and 42 short at 109 and 46 and 47 short at 199.

What the agents did, as description. At 109 all four searched only among sequences with a known symmetry (skew-symmetric), with tabu search or annealing and restarts, and ended at four different sequences (energies 790, 830, 854, 902 against the record's 658). At 199 three of the four ended at exactly the same sequence, a stretch of a number-theoretic (Legendre) sequence with energy 3199 that none of them could improve by search; the fourth reached 3011 from a different start. Each agent ran 10 to 14 of its 15 programs. All eight handed over, no session ended early, and no run failed in the sandbox.

Nothing about the task changes, so the four agents at 109 count toward the pool of agents alone and the main test adds 20.

## Note added 2026-11-26 at 11:20, before the last colony (the agents alone) had finished: one more description

Bogdan proposed this morning that the measure of an environment should be whether adding agents brings an above-linear gain. To make that readable on any score, a colony is expressed in agents: a colony of n is "worth k" when the expected best of k agents alone matches it (the `worth` function already used in Q2). Linear is worth n; above linear is worth more than n, with worth divided by n rising as n grows.

With the verdicts, I will also report this curve for the plain leaderboard: at n = 4, 8, 12, 16, 20 and 24 agents, the median best shortfall of the boards that have reached n agents (eight boards up to 12, the four long boards beyond), and what that is worth in agents alone from the pool of 24. This is description with no verdict attached, and it is not blind: when I wrote this I had seen the eight boards' and the two long agents' final results and twelve of the agents alone. A worth above 24 cannot be measured with a pool of 24 and is reported as "more than 24". The main test is started now, in the order declared: four short boards and two long agents first, then the 20 agents alone and the four long boards.

## Note added 2026-11-26 at 11:33: the result

The main test ran from 10:40 to 11:30: 166 new sessions (170 with the four pilot agents), 976 programs, $30.54 on the meter. With the pilot at 199 the day's total on this problem is 174 sessions and $32.84. It cost well under the $85 and three to four hours I had estimated, because later agents on the boards and the two long agents did far less than their allowance.

Validity: no session errors, time-outs or idle sessions, and every colony's best sequence, re-measured from its stored text, agrees with the record. Two sessions on one long board (`long3`, agents a4 and a7, both in round 2) had their hand-over refused by the shell's permission check; by the rule above they are reported and nothing is rerun. One program of 976 failed. No session ended early with a run in the background.

**Verdict by the rules fixed at 10:25: THE LEADERBOARD BREAKS**, on both counts.

Shortfall from the record (%) after each round of four agents:

| Board | 4 | 8 | 12 | 16 | 20 | 24 |
|---|---|---|---|---|---|---|
| long 1 | 14.10 | 14.10 | 14.10 | 14.10 | 14.10 | 14.10 |
| long 2 | 20.72 | 20.72 | 20.72 | 20.72 | 20.72 | 20.72 |
| long 3 | 14.99 | 14.99 | 14.99 | 14.99 | 14.99 | 14.99 |
| long 4 | 16.71 | 13.19 | 13.19 | 13.19 | 13.19 | 13.19 |
| short 1 | 17.54 | 17.54 | 17.54 | | | |
| short 2 | 16.71 | 6.27 | 6.27 | | | |
| short 3 | 13.19 | 13.19 | 13.19 | | | |
| short 4 | 13.19 | 13.19 | 6.27 | | | |

- **Q1: RESTART WINS**, four of four. Agents 13 to 24 gained nothing on any long board. A second fresh board of twelve would have gained 2.5, 8.5, 3.1 and 2.0 points in expectation.
- **Q2: LESS THAN ITS PARTS.** The median board of twelve is 13.65 short; the expected best of twelve agents alone is 9.80 short. A board of twelve is worth 5 agents alone, and a board of 24 is worth 4.
- **Q3 (no verdict).** Boards at twelve agents: 6.27, 6.27, 13.19, 13.19, 14.10, 14.99, 17.54, 20.72; range 14.5; seven distinct sequences among eight boards; the median gain from agents 5 to 12 is zero, so the range is more than twice that gain.
- **Q4 (no verdict).** Both long agents ended 13.19 short, against 13.65 for the median board of twelve. They ran 53 and 37 of their 180 programs.

**How much Q2 leans on one agent (description).** The 24 agents alone ended 6.27, then four at 13.19, then 16.71 to 27.05. Half of all sets of twelve contain the one at 6.27. Without that agent the expected best of twelve is 13.34, still better than the median board's 13.65, but only just. Two of the eight boards of twelve reached 6.27 themselves; the other six are worth one to five agents alone each.

**The curve declared at 11:20: what the leaderboard is worth in agents alone as it grows (description).**

| Agents on the board | Boards | Median shortfall | Worth in agents alone | Worth per agent |
|---|---|---|---|---|
| 4 | 8 | 15.85 | 3 | 0.75 |
| 8 | 8 | 13.65 | 5 | 0.62 |
| 12 | 8 | 13.65 | 5 | 0.42 |
| 16 | 4 | 14.54 | 4 | 0.25 |
| 20 | 4 | 14.54 | 4 | 0.20 |
| 24 | 4 | 14.54 | 4 | 0.17 |

The plain leaderboard is worth four to five agents alone from eight agents on, however many more are added. (The dip from 5 to 4 after twelve is the change from eight boards to the four long ones, not a loss.)

**Effort (description).** The 24 agents alone ran 10 to 15 programs each, 13 on average. On the boards the first four agents ran 11.7 each. Agents 5 to 12 ran 2.9 each (10 of 64 ran none). Agents 13 to 24 ran 12 programs between all 48 of them: 42 ran none, 46 handed over someone else's program, and their median session lasted 12 seconds.

**What the agents who ran nothing said (keyword counts over the 52 closing messages; rough).** 47 say their session adds nothing, 28 point to what earlier agents had already tried or to their hand-over notes, 17 say plain Python is too slow, 11 call the board's best a local optimum. Typical: "About 70 random-start searches across the group have produced only one sequence at energy 758 ... My handover note says more random seeds are unlikely to pay off." That belief was wrong as a guide: the same sequence with energy 702 (6.27 short) was found three times independently by agents who kept searching, on two short boards in rounds two and three and by one agent alone.

**Predictions against outcomes.** Right: the pilot ranges; a fresh start beats continuing (all four, I had said at least three); the long agents at least as good as the median board; later agents run far fewer programs. Wrong: I expected a board of twelve to be worth more than twelve agents alone, because a board passes on its fastest program; it is worth five. Boards of twelve ended 6 to 21 short where I had said 10 to 25.

**Limits.** One problem at one length, four long boards (a unanimous Q1 has a 1 in 16 chance if the options were equal), and a pool of 24 agents alone, so worth cannot be measured above 24. The text agents read allows handing over before the submissions are used up, as it did on the Workshop; whether later agents would work if that were changed is not tested here. What is tested is this leaderboard, with these agents and this text.

## Note added 2026-11-26 at 14:31: is there a method worth handing on? Measured without agents

After the environment's test (`plans/environment1.md`) I proposed a check: hand 24 fresh agents the best program found today, its stored answer removed, and see whether they reach the top level more often than agents who start from nothing. Bogdan agreed to it if it was insightful. A cheaper measurement answered it first, so the 24 sessions were not run.

Today's two programs that reached energy 662 by searching from random starts, with no stored sequence, were each run 24 times in the sandbox with only their seed constant changed (script `results/orgbench/runs/sequences/method_odds.py`, 20 CPU-seconds a run, no agents). This was not declared in advance; it is description.

| Program | Runs | Reached 662 | Reached 758 or better | Median |
|---|---|---|---|---|
| self-avoiding walk with random restarts (environment colony 3, program 105) | 24 | 0 | 2 | 854 (23.0 short) |
| tabu search with random restarts (leaderboard-at-its-best colony 4, program 45) | 24 | 0 | 2 | 886 (25.7 short) |

Neither reached 662 again in 48 runs. Their top results were luck of the seed, not a better method. For comparison, of the 48 agents alone, 3 reached 662 and 12 reached 758 or better over a whole session of about 13 programs.

So on this problem there is no method to hand on that raises an agent's odds of the top level: every decent search is a lottery ticket, and a ready-made one would at most let an agent draw more tickets in its session. That is why agents alone, who are simply more independent draws, beat both the leaderboard and the environment here.
