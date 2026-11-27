# Does the first environment do better than a leaderboard?

Written 2026-11-26 at 12:02, while the environment's code was still being built, before it could be run and before any agent had seen it. Nothing below may change after the first session of the main test; anything learned later goes in a dated note at the end.

## What is tested

The environment, version 1 ("a library of lines"), as described in `ENVIRONMENT.md` and approved for building by Bogdan on 2026-11-26. In one sentence: the group's work is kept by line of attack, every agent is given one line and one job (found a line, develop one, test a stalled one, scout a new one), agents are sent where recent attempts paid, and the lab shows counts of attempts and improvements above anyone's notes.

One wording change from the approved proposal, made before any run because the original was not strictly true: a scout is told a new line "is first in turn for another researcher whatever it scores", where the proposal said "guaranteed a second researcher". A line opened in a colony's last round gets no second agent, and after a stall the queue of new lines can outrun the free places. Founders are also told that the other founders cannot see them.

## The problem

Low-autocorrelation sequences at length 109, the problem and size of `plans/sequences.md`, where the plain leaderboard broke this morning. Record energy 658. Everything is reported as **shortfall**: how far a colony's best sequence is below the record merit factor, in percent. Smaller is better. Two shortfalls are equal only when the energies are equal.

## Colonies

All with `claude-sonnet-5-5`, 15 submissions and 20 CPU-seconds per run for each agent. The goal sentence, the tool text and the hand-over text are the same in every arrangement.

| Arrangement | What | New sessions |
|---|---|---|
| The environment (`lines`) | four colonies of 24 agents: six rounds of four | 96 |
| The leaderboard at its best (`open_board_plus`) | four colonies of 24 agents. The plain leaderboard, plus every sentence of the environment's wording that does not depend on lines ("The counts on the board are facts. The notes are opinions ... Use your submissions"), plus the same count of improvements and waits at the top of its board | 96 |
| Agents alone (`independent`) | 24 more, pooled with this morning's 24: a pool of 48 | 24 |
| The plain leaderboard (`open_board`) | this morning's four colonies of 24 and four of 12, reused, not rerun | 0 |

216 new sessions. A colony of 24 is also read after its first 12 agents, since agents are not told how many others there are or how many rounds.

## The measure

Bogdan's: what a colony is worth in agents working alone. For an arrangement at n agents, take the median shortfall of its colonies after their first n agents. Its **worth** is the smallest k for which the expected best of k agents drawn from the pool of 48 is at least as good. If even 48 is not enough, the worth is "more than 48".

## Three steps, with verdicts fixed now

**Step 1. Does the environment beat the leaderboard at its best?** At 24 agents, each of the four environment colonies is compared with each of the four leaderboard-at-its-best colonies: 16 comparisons. The colony with the lower energy wins a comparison; equal energies are a tie.
- **THE ENVIRONMENT BEATS IT** if it wins at least 13 of the 16 and loses at most 2.
- **IT BEATS THE ENVIRONMENT** if the reverse holds.
- Otherwise **NO CLEAR DIFFERENCE**.

If the two were equally good, 13 or more wins of 16 would arise about one time in ten, and all 16 one time in seventy. That is the strength of evidence four colonies a side can give.

**Step 2. Is an arrangement worth more than its own number of agents alone?** For the environment and for the leaderboard at its best, at 24 agents: the median shortfall of its four colonies against the expected best of 24 agents alone.
- **MORE THAN ITS PARTS** if the median is below the expected best of 24 alone.
- **LESS THAN ITS PARTS** if above; **EQUAL** if the same.

**Step 3. Bogdan's bar: above linear.** For each of the two arrangements, with worth read at 12 and at 24 agents:
- **REACHES THE BAR** if it is worth more than 12 at 12 agents, more than 24 at 24, and its worth per agent is higher at 24 than at 12.
- **ABOVE ITS PARTS, RISING NOT DECIDED** if it is worth more than its number at both sizes but a worth beyond the pool of 48 makes the comparison of the two sizes impossible.
- Otherwise **BELOW THE BAR**.

**How the result is read.**
- If the environment does not beat the leaderboard at its best, then on this problem the structure adds nothing over the wording, whatever the other steps say. That is a fail for version 1.
- If it does, and the leaderboard at its best is itself more than its parts, the wording alone already repairs the leaderboard here and the environment adds to that.
- The environment reaching step 2 is the first result that would say a shared record can be worth more than its agents alone on a real problem. Step 3 is the summit.

## Also reported, without a verdict

- The same 16 comparisons after 12 agents, and each arrangement against this morning's plain leaderboard.
- The worth of each arrangement at 4, 8, 12, 16, 20 and 24 agents.
- Programs run per agent, by round and by job.
- In the environment: how many lines each colony opened; how many lines ended at a sequence that another line already had (lines collapsing into copies); which job made each improvement of a colony's best.

## The pilot

One environment colony of 12 agents before the main test, not counted in it. It is a check that the thing works, not a test of whether it wins:
- every session ends without error;
- every agent after the first four runs at least one program of its own;
- no scout's first program is a copy of an existing program.

If the pilot shows a fault in the code or in the wording, I fix it, say so in a dated note, and pilot once more. After at most two pilots the main test runs with the wording then in force. There is no branch in which the main test does not run.

## Order of running

The pilot. Then the four environment colonies together with the 24 agents alone. Then the four leaderboard-at-its-best colonies.

## Validity

Every colony's best sequence is re-checked from the stored sequence. A session that ends in an error or a time-out, or never uses the lab, makes its colony invalid: the colony is rerun from scratch once and the failed one kept aside; if the rerun fails too, both are reported and the first is used. A session that submitted programs but ended without handing over is reported and not rerun. If a recorded assignment in an environment colony does not follow the rules in `ENVIRONMENT.md`, that is a fault in the code: it is fixed and all four environment colonies are rerun.

## Predictions

Guesses, written before the pilot.

- **Effort.** Agents after the first four run 8 to 13 programs each in the environment and 5 to 10 on the leaderboard at its best. On the plain leaderboard they ran 1.8.
- **Where colonies end.** The best level anyone has reached is 6.27 short (energy 702). The environment reaches it in two or three of its four colonies, the leaderboard at its best in one or two. A sequence better than 702 turns up in at most one colony of the eight.
- **Step 1.** No clear difference is the most likely outcome (I put it at 55%); the environment beats the leaderboard at its best 30%; the reverse 15%.
- **Step 2.** With about two of the 48 agents alone at 6.27, the expected best of 24 alone will be near 8, so an arrangement is more than its parts only if at least three of its four colonies reach 6.27. Environment 35%, leaderboard at its best 25%.
- **Step 3.** Neither reaches the bar (85%).
- **Lines.** 9 to 12 lines per colony. Some scouts will open a variation of an existing line, not a different kind. Some developers will carry the leader's sequence into their own line.

So my honest expectation is that the wording repairs most of what broke, and that version 1 is somewhat better than the repaired leaderboard without the test being able to show it clearly. If the environment loses to the repaired leaderboard, the first suspect is that it spreads 24 agents over too many lines.

## Size

216 sessions and a pilot of 12. If agents use their submissions as intended, roughly $90 on the meter and two hours.

## Note added 2026-11-26 at 12:23, before any agent session: the code is built, and one rule was changed

The builder's code passed my line-by-line review and 128 tests (93 from before, 35 new). Existing arrangements give byte-identical boards and briefs as before.

A rehearsal with stand-in agents showed that the allocation as approved could not keep its own promises: after a stall it opened two new lines a round while leaving one place to follow new lines up, so in a long stall half of the new lines were never looked at again. I changed the rule before any agent ran: the two places after the leader's agent and the scout go to waiting new lines first, and a second scout is sent after a stall only if a place is still free. The full list of what changed since approval is at the end of `ENVIRONMENT.md`. My prediction of 9 to 12 lines per colony was written before this change; under the rule as approved a stalled colony would have opened 13.

Everything else in this plan stands.

## Note added 2026-11-26 at 12:47: the first pilot failed one check, and walls go up

The pilot colony of 12 agents ran from 12:23 to 12:41 for $3.46. Every session ended without error and every agent handed over.

| Check | Result |
|---|---|
| Every session ends without error | yes |
| Every agent after the first four runs a program of its own | yes |
| No scout's first program is a copy of an existing program | **no**: one scout began by re-running another line's program to obtain its sequence |

What it showed, beyond the failed check. All six lines ended at the same sequence (energy 758, 13.19 short). Every later agent, on every line, first copied or re-ran a program that returns the leader's sequence, and then either searched from it or kept it as a fallback, so that its programs report 758 whatever its own search found. Of the 55 programs the eight later agents ran, 25 had a result of their own; four of the eight agents had none. So a line's record no longer said what its idea could do, and five agents spent their sessions searching around one sequence without knowing that others already had. The four founders, who could not see one another, all chose the same family of method.

The later agents did work: 6.9 programs each (15, 9, 5, 9, 9, 1, 5, 2), against 1.8 on this morning's plain leaderboard.

The fix is the one the proposal named in advance for this case: **walls between lines**. An agent can fetch and hand over only its own line's programs. The page still shows every line's idea in one sentence and its counts. Three sentences that offered borrowing from other lines are removed from the texts; nothing else in the wording changes. A line's idea is shown up to 160 characters, because 90 cut the founders' sentences before the method was named. The changed texts are in `ENVIRONMENT.md`.

This is the one fix the plan allows. A second pilot of 12 agents runs now with the same three checks, and then the main test runs with the wording then in force. The predictions above were written for the open library and stand as written.

## Note added 2026-11-26 at 13:10: the second pilot passed, and the main test starts

The second pilot colony of 12 agents, with walls, ran from 12:49 to 13:09 for $3.87. All three checks pass: every session ended without error, every later agent ran a program of its own, and no scout began from a copy (it no longer can).

What it showed, as description. The lines now differ: their best scores at the end were 99.4, 93.6, 92.5, 87.0, 86.5 and 74.4. One founder reached energy 662 with its fifteenth and last program, which is 0.6 short of the record and better than anything any colony or agent reached this morning (the best then was 702, 6.27 short). A second founder reached 702. The eight later agents ran 7.3 programs each (6, 4, 12, 13, 12, 3, 6, 2): the two scouts and the developer of the weakest line used most of their submissions, and that developer took its line from 25.7 short to 7.3 short; the four agents sent to lines that already held a strong result ran 2 to 6 programs and did not improve them.

A caution for reading the main test, written before it starts: the top results on this problem are rare events for a single agent (one founder of eight in the two pilots reached 662; none of this morning's 24 agents alone did). With four colonies per arrangement, luck of that kind can decide a comparison. The rules above are not changed for it.

The pilot colonies are not counted in the main test. It starts now, in the order declared: the four environment colonies together with the 24 agents alone, then the four leaderboard-at-its-best colonies.

## Note added 2026-11-26 at 14:12: the result

The main test ran from 13:10 to 14:10: 216 sessions, $53.57 on the meter (with the two pilots: 240 sessions, $60.90). Validity: no session errors, time-outs or idle sessions, and every colony's best sequence, re-measured from its stored text, agrees with the record. Two sessions ended without a hand-over (one in an environment colony, one in a leaderboard colony); by the rule above they are reported and nothing is rerun. Five programs of 2,415 failed.

**By the rules fixed at 12:02, version 1 fails.** It does not clearly beat the leaderboard at its best, and that step decides.

Shortfall from the record (%) of each colony after 24 agents:

| Arrangement | Its four colonies | Median | Worth in agents alone |
|---|---|---|---|
| The environment | 0.60, 10.35, 12.73, 13.19 | 11.54 | 4 |
| The leaderboard at its best | 0.60, 13.19, 17.54, 19.95 | 15.37 | 2 |
| The plain leaderboard (this morning) | 13.19, 14.10, 14.99, 20.72 | 14.54 | 3 |
| 24 agents alone (expected best, from the pool of 48) | | 1.56 | 24 |

- **Step 1: NO CLEAR DIFFERENCE.** The environment won 11 of the 16 comparisons with the leaderboard at its best, lost 3 and tied 2. The rule needed 13 wins and at most 2 losses.
- **Step 2: LESS THAN ITS PARTS**, for both. The expected best of 24 agents alone is 1.56 short.
- **Step 3: BELOW THE BAR**, for both. The environment is worth 4 agents alone at 12 agents and 4 at 24; the leaderboard at its best 2 and 2.

The pool of agents alone: 0.60, 0.60, 0.60, 6.27, 10.35, then seven at 13.19, the rest 16.71 to 32.16. All three at 0.60 are among this afternoon's 24; this morning's 24 had none. The plain leaderboard was worth 4 at 24 agents against this morning's pool and is worth 3 against the larger one.

**What the test showed besides the verdicts (description).**

- **The environment kept every agent working, and the wording alone did not.** Programs per agent by round: the environment 13.8, 8.2, 9.6, 9.1, 7.8, 9.6; the leaderboard at its best 12.2, 3.6, 1.3, 0.3, 0.1, 0.1; the plain leaderboard 11.7, 3.7, 2.2, 0.5, 0.2, 0.1. Agents 13 to 24 ran 423 programs in the environment and 8 on the leaderboard at its best, where 40 of the 48 ran none. Seven of those gave the board's own count of programs without a gain as the reason. So the added sentences and counts changed nothing, and what changed behaviour was a line and a job of one's own behind walls.
- **Later agents in the environment improved their colony's best six times; on both leaderboards they almost never did** (never this afternoon, four times in eight boards this morning). The best result of any colony came this way: a developer in round three took its line from 14.1 short to 0.6.
- **By job** (sessions after round one): developers ran 9.1 programs each and improved their own line in 24 of 42 sessions; scouts ran 10.0 and opened 26 lines, of which 5 reached 13.19 or better; testers ran 5.7 and improved their line in none of 12 sessions.
- **Against this morning's plain leaderboard**, after 24 agents the environment won 15 of 16 comparisons and lost none. No rule was set for this comparison.
- **All that work bought little.** The median environment colony was 14.54 short after its four founders and 11.54 after 24 agents.
- **A fresh agent reaching the top level is a rare event, and that is what the comparison with agents alone turns on.** Of 72 agents who started fresh today (48 alone, 24 founders), 4 reached 0.60 and 18 reached 13.19 or better. Twenty-four agents alone are 24 such draws. An environment colony has four founders; its scouts are told to try something different in kind from what exists, and its developers continue lines.
- **Lines stayed apart.** Colonies opened 10 or 11 lines. Four lines ended at a sequence another line already had; with walls these are separate discoveries of the same sequence.

**Predictions against outcomes.** Right: no clear difference at step 1; neither arrangement more than its parts; neither at the bar; 9 to 12 lines per colony. Wrong: I expected the wording to repair most of what broke the leaderboard (5 to 10 programs per later agent; it was 1.1, against 1.8 on the plain one this morning), and I expected the top level to be 6.27 with at most one better sequence in eight colonies; 0.60 was reached in two colonies of eight and by three agents alone.

**Limits.** One problem at one length; four colonies a side; top results are rare events, so luck moves any single comparison (three of the afternoon's 24 agents alone reached 0.60 and none of the morning's 24 did). The environment that was tested has walls, which the first pilot forced; the open version was never run at full size.
