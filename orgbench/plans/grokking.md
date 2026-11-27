# Grokking as a problem for many agents: the map, not the speed-up

Written 2026-11-26 at 17:43. The two checks without agents below are fixed now, when I had seen the first 5 of the second pilot's 96 runs (all 5 grokked) and before its table or any learning curve was read. The agent run in the last section is a proposal: nothing with agents runs on this problem until Bogdan has seen it.

## Why not the April problem as it stood

April's task (`demo/sedr`) asked agents for a policy that makes a small transformer grok sooner. I ran that task's own judge, unchanged, on the CPU with three seeds and the obvious policies, no agents (`results/orgbench/runs/grokking/scan/`, 69 training runs, 17:11 to 17:31):

| Policy | Groks at step (three seeds) | Mean |
|---|---|---|
| nothing | 9,400, 6,800, 8,300 | 8,167 |
| learning rate times 10 throughout | 500, 600, 500 | 533 |
| learning rate times 5 and weight decay 2 | 800, 600, 500 | 633 |
| April's verified policy (learning rate times 3 from the first spectral collapse) | 3,400, 3,100, 3,100 | 3,200 |
| project onto the signal directions throughout | never | |
| project away from them | 8,400, 5,500, 5,600 | 6,500 |
| clip gradients at 1.0 | 12,500, 6,900, 7,100 | 8,833 |

One setting every agent knows from the literature (a much larger learning rate) removes the delay altogether: the network groks at the step where it finishes memorising. Nothing built on the spectral signals came near it. So "make it grok sooner" is one experiment's work, the fourth real problem in a row that one agent finishes at once (spread points, sequences, next-character prediction, this). The two questions from `feedback`: does the agent already know the method (yes), can one session gather the evidence the problem needs (yes, one run).

The same scan shows what is not known in advance: where grokking stops happening and how unevenly. Weight decay 0.3 never groks at the usual learning rate and weight decay 5 never even memorises; learning rate times 3 with weight decay 3 gave 900, 1,600 and 4,000 on three seeds, and learning rate times 10 with weight decay 0.3 gave 4,500, 1,400 and not at all.

## The problem

It is the shape of the project's first grokking demo (`demo/grokking`, agents discovering the optimizer and weight-decay interaction), with an objective score.

- **An experiment is one real training run** under settings the agent chooses: the operation (add, subtract, multiply, divide, all mod 97), the fraction of pairs trained on, learning rate, weight decay, the scale of the starting weights, the batch size. The lab's own code trains on the Mac, on CPU cores and the GPU, and reports whether and when the network grokked within a cap of steps. No agent code takes part in training.
- **The agent's program is a predictor**: given settings, how many steps until the network groks. It is plain Python and runs in the Docker sandbox like every agent program so far.
- **The score** is how well the predictor does on 300 settings nobody has run, each trained twice beforehand: 100 x (1 - mean squared error / variance) on log2(steps), a run that did not grok counting as the cap. 0 = the same answer for every setting, 100 = exact.
- **A session holds 8 experiments**, so twelve sessions hold 96.

Code: `orgbench/tasks/grokking/` (`trainer.py` and `space.py` mine; the task around them built by the Opus builder to my design and reviewed by me before use).

## Two checks without agents, fixed now

From a pilot of 96 random settings, one real run each (`results/orgbench/runs/grokking/pilot/`; a first pilot with wider bounds, where 3 of 20 runs grokked, set the bounds and is kept in `runs_wide/`):

1. **Not mostly one answer.** Between 35 and 75 percent of random settings grok within the cap. The cap is the one of 5,000 and 10,000 that satisfies this; 5,000 if both do. If neither does, the bounds are wrong and are redrawn once, with a third pilot.
2. **More evidence keeps paying.** For the better of two plain learners (a straight-line fit and the average of the three nearest runs; `pilot/curve.py`), the median score with 64 runs is at least 15 points above the median score with 8 runs.

If check 2 fails, one session's evidence is worth about as much as a colony's, the problem is not bigger than one agent, and it is dropped without any agent run.

## The first agent run (proposal, not started)

One question each, sizes and readings to be fixed in this file before the first session and after Bogdan has seen the brief.

- **Does evidence pool for real agents?** Twelve agents alone against leaderboards of twelve.
- **Is there anything for an environment to win?** Leaderboards of twelve against one agent holding all 96 experiments.
- As description: whether the four agents of a round choose the same settings, which is what cost the Staircase leaderboard 21 points.

Intended size: twelve alone, three leaderboards, two single agents: 50 sessions, about $15 to $20, and about 300 training runs (under an hour of the Mac).

## Note, 2026-11-26 17:55: the two checks, and a change of score made after seeing them

The second pilot ran 17:41 to 17:51: 96 random settings, one real run each, 509,900 training steps in 9.9 minutes on eight CPU lanes and two GPU lanes together (858 steps a second in all; 92 a lane on the CPU, 116 on the GPU).

**Check 1, not mostly one answer: passes, and the cap is 5,000.** 55 of 96 random settings grok within 5,000 steps (57 percent) and 60 within 10,000 (62 percent); both are inside 35 to 75, so the rule takes 5,000.

**Check 2, more evidence keeps paying: passes by its letter and shows the score was the wrong instrument.** With the one-number score (log2 of the steps, a run that did not grok counting as the cap), the better plain learner went from -22 with 8 runs to -3 with 64. That is 19 points, more than the 15 the rule asked for. But both are below zero: with 64 real runs neither a straight-line fit nor the nearest runs predicts better than answering the average every time (`pilot/curve.txt`), and a learner told the shape of the surface does no better (`curve2.txt`). I do not count that as "evidence pays".

Why, from the list of runs: below a learning rate times weight decay of about 0.0035 every run grokked (46 of 46), faster the larger that product; above about 0.01 none did (0 of 21); in between it is a coin's throw that depends on batch size, fraction and seed. One number has to say both whether and when, a run on the wrong side of that cliff is off by two to three doublings, and a handful of those outweigh everything else.

**Change, made after seeing this and before any agent or any truth run:** the score becomes two questions, each scored as before (100 x (1 - mean squared error / variance)), and a program's score is their average.
- **Whether:** the program gives the chance that a run groks within the cap; it is compared with the share of that setting's runs that did.
- **When:** the program gives the steps it takes when it does; compared, as log2, with the runs that grokked.

Under this score (`curve3.txt`, computed after the change, so a description and not a test that was passed): a plain learner's "whether" goes 15, 29, 39, 47 with 8, 16, 32, 64 runs; "when" stays near zero for plain learners at every size (12 at best), although runs repeated with other seeds differ by only a fifth to a half of a doubling, so there is structure in "when" that a straight line does not catch. Taken together: about 0 with one session's 8 runs, about 30 with 64. So one session's evidence gives almost nothing, twelve sessions' gives a plain learner about 30, and what would lift it further is finding the right form, which is the part I cannot measure without agents.

What this leaves open, plainly: the range between agents alone and a full colony may be 30 points rather than the 50 it was on the synthetic machine tasks, and I do not know the ceiling.

## Note, 2026-11-26 18:20: the first agent run, fixed before the truth exists

Written while the 600 training runs of the truth were under way (20 of 600 done) and before anything was scored against them. It replaces the sketch under "The first agent run" above. It starts only on Bogdan's word.

The task as built and reviewed: `orgbench/tasks/grokking/` (206 tests pass). Training runs on the Mac directly, eight CPU lanes and two GPU lanes shared by every colony. Three things changed in my review of the builder's work: a whole number written as 256.0 is accepted and an infinite one refused cleanly; a practice question whose runs all came out the same (all eight grokked, say) is not scored instead of scoring -100; and the brief tells agents to give their best guess of the chance where they cannot tell, not 0.5. The exact briefs are in `results/orgbench/runs/grokking/briefs/`.

**Arrangements**, all on the world of seed 1, `claude-sonnet-5-5`, 8 experiments and 15 submissions a session:

| Arrangement | What it is | Colonies | Sessions |
|---|---|---|---|
| Twelve agents alone (`independent`) | each sees only its own 8 runs | 1 | 12 |
| Leaderboard of twelve (`open_board`) | three rounds of four; every run and program shared | 3 | 36 |
| One agent holding everything (`solo_long`) | one session with all 96 runs | 2 | 2 |

50 sessions and 576 training runs: about an hour of the Mac and $15 to $20.

A colony's score is the benchmark's delivered score: the true score, on the 300 held-out settings, of the program it ends up choosing (the average of "whether" and "when"). For the agents alone I also take each agent's own hand-over.

**Readings.**
1. **Evidence pools** if at least two of the three leaderboards deliver more than the best of the twelve agents alone (the highest true score among their twelve hand-overs).
2. **There is room for an environment** if the median of the two single agents is at least 8 points above the median of the three leaderboards.
3. As description, **do agents who arrive together run the same experiments:** in each leaderboard's first round, the share of its 32 runs that have a near-twin run by another agent of that round (same operation and batch size, fraction within 0.05, and learning rate, weight decay and starting scale each within a factor of 1.25).

**What each outcome leads to.**
- Reading 1 fails: at this size the map is not bigger than one agent. I stop and say so; nothing is built on it.
- Reading 1 holds and reading 2 fails: a leaderboard of twelve, four at a time, is already as good as one mind. The next question is scale (more agents at once), not a new environment.
- Both hold: there is a gap to close, and the first thing to test on it is what Staircase pointed at, deciding who measures what among agents who arrive together.

With three and two colonies these are coarse readings; a gap under about 10 points between two arrangements cannot be told from chance here.

**Predictions.**
- Agents alone: median true score between -10 and 15, the best of the twelve between 15 and 35.
- Leaderboards: median between 25 and 50.
- Single agents: between 35 and 60.
- Reading 1 holds: two chances in three. Reading 2 holds: one in two.
- Near-twins: at least a quarter of a leaderboard's first-round runs.

## Note, 2026-11-26 18:49: the truth, and two yardsticks without agents

The world of seed 1 was trained 18:18 to 18:48: 300 settings, two runs each, 600 real training runs, 2,053,750 steps in 30 minutes on eight CPU lanes and two GPU lanes (`results/orgbench/worlds/grokking/seed1.json`; read by `results/orgbench/runs/grokking/world_read.py`). The trainer and the settings are frozen from here on, since every agent's run must come from the same code as the truth (first 16 characters of their SHA-256: trainer.py 27d483b797224798, space.py fcf1bbf9c739656c).

- 288 of the 600 runs grokked within 5,000 steps (48 percent). Of the 300 settings, 140 never grokked, 128 grokked both times, and 32 once.
- "When" has a truth for 160 settings; among them the steps run from 400 to 4,950, median 1,350.
- **What a perfect program could score: about 85** (88 on "whether", 82 on "when"). It cannot be 100 because two runs of the same setting differ: they disagree on whether in 11 percent of settings, and where both grok their steps differ by a factor of about 1.4.
- **GPU against CPU: no difference found.** 49 percent of GPU runs grokked and 48 percent of CPU runs. In the 112 settings that happened to get one run on each, 6 grokked only on the GPU and 5 only on the CPU, and where both grokked the GPU run was 0.10 doublings sooner with a standard error of 0.09.

**A plain fit to random runs, scored on this truth exactly as a hand-over is** (`pilot/yardstick.py`: a logistic fit for whether, a straight line for when, fitted to n of the pilot's 96 random runs):

| Runs held | 8 | 16 | 32 | 64 | 96 |
|---|---|---|---|---|---|
| Score | -44 | -36 | 9 | 33 | 41 |
| whether | 8 | 16 | 32 | 48 | 53 |
| when | -100 | -96 | -17 | 17 | 29 |

So on the real test: one session's 8 runs are worth nothing to a plain fit (an agent who knows that would answer the average and score about 0), twelve sessions' 96 runs are worth about 41, and a perfect program about 85. I wrote the first agent run's predictions before these numbers existed and leave them as they are.

## Note, 2026-11-26 19:04: dress rehearsal with stand-in agents and real training

18:49 to 19:04: the three arrangements side by side with scripted stand-ins (`results/orgbench/runs/grokking/dress/`), one colony each, 288 real training runs through the lab. No lab failure, no session error, every session handed over, runs spread over both kinds of lane. It checks the machinery only: the stand-in fits a crude nearest-runs predictor to random settings, and its scores (-4, -36 and -12 delivered) say nothing about agents. One thing it does show about the instrument: the leaderboard's delivered program scored -36 while a program on the same board scored 13, because the colony takes the highest claim and an early program checked on few runs had the highest practice score. With real agents I will report the best program on each board beside the delivered one, as description; the readings stay on the delivered score as fixed.

## Note, 2026-11-27 00:27: the go-ahead, a smoke check with real agents, and one thing fixed before the run

Bogdan said "Yes, start it". Before the run I ran a smoke check that is not counted: four agents alone, 00:22 to 00:24, $0.37, 32 training runs (`results/orgbench/runs/grokking/first/smoke/`). Four and not the two I had announced, because the alone arrangement runs in rounds of four.

**The machinery works with real agents.** Every session ran its 8 experiments from one file, submitted a program that loaded and was scored, and handed over. No refused command, no lab failure, no error.

**What the four did**, as description:
- Each spent all 8 runs changing one setting at a time around the standard setting. 29 of the 32 runs have a near-twin run by another agent; the 32 runs cover 12 different settings.
- The standard setting lies where everything groks, so 30 of the 32 runs grokked and only one run landed beyond the cliff.
- Each wrote one program from hand-set effects with an offset fitted to its runs, submitted once, and handed over after about 100 seconds.
- True scores: -60, -59, -53 and -7. Their own estimates: 12, 25, 25 and 30. They claimed 68 points too much on average.

My prediction for agents alone (median between -10 and 15) is already wrong for these four. I assumed an agent holding 8 runs would know they tell it little and answer close to the average; instead each extrapolated from the neighbourhood it had measured, where everything groks, to a test where half the settings do not.

**Nothing in the task or the brief is changed.**

**Fixed now, before any leaderboard or single agent has run.** A colony delivers the hand-over with the highest claim. With claims 68 points too high from agents who hold few runs, a leaderboard may deliver an early over-claimed program while holding a much better one. The readings stay on the delivered score, as written at 18:20. Beside each I will give the same comparison on the best program each colony produced (the highest true score in its record; for the agents alone the bar is already set that way). If reading 1 fails on delivered scores and holds on the best produced, the finding is that the leaderboard pooled the evidence and could not choose its own best program. I will say it in those words, and the consequence written for a failed reading 1 ("the map is not bigger than one agent") does not follow from that case. This is an amendment made after the smoke check and before the run.

**Launch order.** The agents alone and the three leaderboards start together; the two single agents start after them. With everything at once, a single agent's file of 96 runs would wait behind 128 others, and one command could take over 20 minutes; a separate test of whether a session survives a 15-minute command is still running. Colonies share nothing but the machine, so the order does not touch the scores.

## Note, 2026-11-27 00:41: the run stopped after six minutes, a fault in the hand-over, and its repair

The agents alone and the three leaderboards started at 00:27. I stopped all four at 00:34, in their first rounds: the shell that agents work in had refused 3 of the first 17 hand-over commands, all three on leaderboards, and each of those agents took the refusal as final and ended without handing over. A colony's delivered program is chosen among hand-overs, and later agents read hand-over notes, so the run could not be read. It is kept in `results/orgbench/runs/grokking/first/stopped_0034/` and is not counted ($1.54 recorded, plus the sessions cut off at the stop).

**Cause, found with small real sessions** (`deny_test` in the scratch folder; a cent each). The note was typed into the command, which made commands of 880 to 1,000 characters. The three refused commands, repeated word for word:
- on an idle machine: 0 of 3 refused (and 0 of 6 further long notes);
- with the processor fully loaded, as it is during training: 1 of 9 commands refused, then 4 of 18.
So the Claude CLI's check of a command fails at times for a long command when the machine is busy, and it fails closed. My smoke check did not catch it: four agents make too little load.

**Repair.** The note goes in a file and the command stays short: `python3 lab.py handover ID ESTIMATE LOW HIGH NOTEFILE`. Under the same full load: 0 of 18 refused, with the old form refused 4 times in 18 beside it. The hand-over paragraph of the brief changed accordingly and now also says that the lab keeps the first 600 characters of a note, which was always so and was not said. Nothing else in the brief changed (`results/orgbench/runs/grokking/briefs/`, regenerated).

Two guards added while there, neither changing what an agent can learn: the lab tool reads only files of the agent's own folder, and an agent can no longer edit the lab tool or its settings (checked with a real session: both refused, ordinary files still written).

Also checked while the run was being prepared: a session survives a command that takes 15 minutes.

**What I saw before stopping**, since it cannot be unseen: first-round programs scored mostly between -83 and -40 on the truth, the best 22; the hand-overs claimed 15 to 60 for programs truly between -61 and 9. The task, the readings, the amendment of 00:27 and the predictions stay as they are.

**Before the restart:** a leaderboard round of four under artificial full load, not counted, because the first smoke check had only agents alone and a quiet machine. Then the whole run from the beginning in fresh folders. While it runs, a check stops it at once if any session ends without a hand-over after a refused lab command.

00:48: the leaderboard round under full load ran clean (`first/smoke2/`, 00:42 to 00:47, $0.85, not counted): all four agents handed over with the note in a file, nothing but a `cp` was refused, no lab failure. All 206 tests pass with the repair. The run restarts now from the beginning.

## Note, 2026-11-27 01:30: the first agent run, its readings, and where the leaderboards lost

Ran 00:48 to 01:26 on the world of seed 1 (`results/orgbench/runs/grokking/first/`): the agents alone and the three leaderboards together, then the two single agents. 50 sessions, 576 training runs, $12.07. No session error or time-out, every session handed over, no lab failure, no lab command refused. With the two smoke checks ($1.23), the stopped run ($1.54 recorded) and the small test sessions, the night cost about $16.

**Scores on the 300 held-out settings.** 0 is answering the average for every setting; a textbook fit to 96 random runs scores 41; a perfect program about 85.

| Arrangement | What it delivered | Best program it produced |
|---|---|---|
| Twelve agents alone | each agent's own hand-over: median -41, best 9 | 9 |
| Leaderboard of twelve (three colonies) | 13, 14, 14 | 30, 34, 25 |
| One agent holding all 96 runs (two) | 40, 55 | 41, 55 |

**Readings**, as fixed at 18:20 and amended at 00:27 (`first/read.py`).
1. **Evidence pools: holds.** All three leaderboards delivered more than the best of the twelve agents alone (12.9, 14.4 and 14.1 against 8.7). On delivered programs the margin is 4 to 6 points, less than the 10 I said cannot be told from chance here. On the best program produced it is 30, 34 and 25 against 9.
2. **There is room for an environment: holds.** The single agents' median is 47.3, the leaderboards' 14.1: 33 points apart where the bar was 8. On the best program produced: 48.2 against 30.2. Each single agent's delivered program scores above the best program any leaderboard produced.
3. **Agents who arrive together run the same experiments:** in the leaderboards' first rounds 17, 26 and 24 of 32 runs have a near-twin by another agent.

**My predictions.** Agents alone: median -10 to 15, it was -41; best 15 to 35, it was 9. Leaderboards: 25 to 50, they delivered 14. Single agents: 35 to 60, they delivered 40 and 55. I gave reading 1 two chances in three and reading 2 one in two; both held. I was right about the single agents and too kind to everyone holding 8 runs.

**What each arrangement did**, from the records (`first/rounds.py`).
- **Agents alone.** 95 of the 96 runs change at most one setting from the standard one, and the 96 runs cover only 16 different settings (the leaderboards' cover 78, 66 and 77, the single agents' 96 each). The second and third rounds, who could not know it, measured again what the first had: 62 of their 64 runs have a near-twin. 90 of 96 runs grokked, because the standard setting lies where everything groks, so nobody saw where grokking stops. Each wrote a program from effects typed in by hand and claimed 12 to 25 for it.
- **Leaderboards.** The first round made the same scan. The second and third saw the shared runs and went elsewhere: runs changing three or more settings went from 12, 0 and 0 of 32 to 26, 24 and 31, and near-twins fell to 1, 3 and 1. Their programs got better each round; the last round's hand-overs truly scored 20 to 30, 27 to 30 and 11 to 25. But a colony delivers the highest claim, and each delivered an earlier program: one from round 1 (claimed 40, truly 13) and two from round 2 (claimed 50 and 58, truly 14 and 14). Claims ran above the truth by a median of 27 to 89 points in round 1 and still 1 to 35 in round 3.
- **Single agents.** Both spread all 96 runs over the whole space: every run changes three or more settings, none has a near-twin, and half of them grokked, as in the truth. Both fitted statistical models to the data instead of typing effects in, and estimated their score within 10 points (46 for a true 40, 45 for a true 55). Each cost $0.61 to $0.70; a leaderboard cost $2.91 to $3.52.

**Where the leaderboards lost**, measured afterwards without agents. These are descriptions, not tests fixed in advance; each scores programs in the sandbox exactly as a hand-over is scored.
- *The same programs with other runs* (`first/refit.py`). The three delivered programs score 12.9, 14.4 and 14.1 as handed over; 17.5, 25.4 and 23.0 if refitted on all 96 runs their colony had by the end; 38.5, 35.3 and 37.7 on 96 random runs. The best of each board's twelve hand-overs scores 30.2, 29.7 and 24.9 as handed over; on random runs the best of the twelve scores 39.6, 53.3 and 39.0 (not always the same program). With only 64 random runs the delivered programs still score 34, 31 and 33 (`first/swap64.py`).
- *What the runs are worth to a textbook fit* (`first/evidence.py`). The twelve lone agents' 96 runs pooled: -44.5. The leaderboards' 96 runs: -1.4, 25.4 and 3.3. The single agents' 96 runs: 26.5 and 42.2. 96 random runs: 40.6.
- The single agents' own programs gain nothing from the swap (40 to 44, 55 to 51): their runs were already as good as random ones.

In round numbers, for a leaderboard: delivered 14; the best program on its board 30, so choosing costs about 16; the same programs on random runs 40, so where the runs were put costs about 10; the single agents 47.

**What limits this.** One world, Sonnet agents, three leaderboards, two single agents and one colony of agents alone. The comparison with random runs rests on one random draw of 96, checked with four draws of 64. And one agent can hold everything here only because 96 runs fit in one session: the result says a leaderboard wastes what twelve agents could do, not that twelve agents are never needed.

**What follows, by the plan.** Both readings hold: there is a gap of about 33 points to close, and the records say where it is. Proposed next step, not started and for Bogdan to decide: an environment on this same problem that differs from the leaderboard in two things, each aimed at a measured loss, run as three colonies of twelve against the three leaderboards above.
1. *Who measures what.* The record holds one shared design for the colony's runs, spread over the whole space, and gives each arriving agent its share of it.
2. *What the record certifies.* The board scores every program again on all the runs the colony holds now, and the colony delivers the top of that board instead of the highest claim.

The rule I would fix for it before it runs: the environment wins clearly if all three of its colonies deliver more than every leaderboard did (above 14.4) and their median is at least 31, half the way from the leaderboards' 14 to the single agents' 47. About $10 for the three colonies plus a smoke check under load; the two changes need building and review first.

## Note, 2026-11-27 10:00: the environment test is approved; its design, rule and predictions, fixed before any code or run

Bogdan asked in the morning whether to look for a bigger problem or to try one of our own environments here, noting that what loses information is a session ending, not a problem being large. My answer: stay on this map, because the one agent holding all 96 runs is a ceiling we can measure only while the problem is small, and the question for an environment is how much of the distance from the leaderboard (14) to that ceiling (40 and 55) it closes. He said "Yes, build it" to the library of lines changed in two places. Nothing below has been built or run yet.

**The environment (organization `library`).** It is the leaderboard of last night in everything except two things, each aimed at one measured loss.

1. *A part of the map of one's own* (aimed at the 10 points lost to where the runs were put).
   - The map is divided into as many parts as the colony has agents, twelve. Each part has a home setting.
   - The homes: the four number settings (fraction, learning rate, weight decay, init scale) are each put on a scale from 0 to 1 along their range, the way the brief says the test's settings are spread (fraction evenly, the other three by ratio). The homes are a Latin hypercube of twelve points on those four scales (each setting takes each of twelve evenly spaced levels once), the one with the largest smallest distance between two homes out of 2,000 drawn at random from the division's seed. Each home also gets one of the twelve pairs of operation and batch size, each pair once, in random order.
   - A part is every setting whose four number settings are nearer to its home than to any other home (straight-line distance on those scales). Operation and batch size are free everywhere.
   - Order: part 1 is the first home drawn; each next part is the home farthest from all parts already numbered, so the four agents of a round are far apart. Agent k gets part k.
   - The lab refuses an experiment line outside the agent's part, says whose part it lies in, and does not count it. A setting that a line does not name stays at the agent's home setting, where a leaderboard agent's stays at the standard setting.
   - Everything else is open as on the leaderboard: every run and every program of every agent can be read and fetched by all.
2. *A board that re-tests* (aimed at the 16 points lost to choosing).
   - At the end of every round the lab scores every different program again, exactly as a submission's practice score is made (four loads, each hiding a quarter of the runs), but with all the runs the colony holds by then as the program's data.
   - The board lists each program with its latest such score and how many runs it was checked on, best first. A program submitted during a round carries the check made at submission, which on an open board is already made on all runs existing at that moment.
   - After the last round the lab makes the check once more on all 96 runs and the colony delivers the program with the highest score (the earlier one if two tie), loaded with all 96 runs. Claims are still recorded with hand-overs and play no part in the choice.

**What is the same as the leaderboards it is compared with.** Three rounds of four; 8 runs and 15 submissions a session; the world of seed 1 and its 300 held-out settings; Sonnet 5.5; the lab tool; the paragraphs on the goal and the hand-over. The brief differs in the organization's paragraphs, in the paragraph that gives the agent its part, and in the experiments section, which says "your home setting" where the leaderboard's says "the standard setting" and gives two example lines that lie inside the part. The exact wording goes to Bogdan before the counted run.

**What the design must not use.** I know from the pilot and the truth that grokking stops along learning rate times weight decay. The division treats the four number settings alike and uses only the ranges and spreads printed in the brief. Nothing in the environment's text says where to look or how to place runs.

**The comparison.** Three `library` colonies of twelve, with division seeds 1, 2 and 3, against last night's three leaderboards (delivered 12.9, 14.4, 14.1), the two single agents (39.9, 54.7) and the textbook fit to 96 random runs without agents (40.6). Read on each colony's delivered score.

**The rule.**
- *Clearly better than a leaderboard:* all three colonies deliver more than every leaderboard did (above 14.4) and their median is at least 31.
- *As good as one agent holding everything, and as a script:* their median is at least 41.
- All three above 14.4 with a median under 31: better than a leaderboard, not clearly.
- Any colony at or below 14.4: the environment fails this test. No rescue runs.

**What the test cannot say.** It changes two things at once, so it cannot say how much each did. One measurement without agents gives the second change alone, and I fix its procedure here before running it: for each of last night's leaderboards, every different program is cross-checked on all 96 of its colony's runs, and the top one, loaded with those 96 runs, is scored on the truth. That number, against the 12.9, 14.4 and 14.1 they delivered, is what the re-testing board alone would have delivered from the same work. It is a description, not part of the rule.

**Reported beside the rule, as description:** what each colony's 96 runs are worth to the textbook fit (leaderboards -1.4, 25.4, 3.3; random runs 40.6); the true score of the best program on each final board against the one delivered; refused lines; how far from home the runs were put; cost and time.

**Machinery and stops.** A smoke check first: one round of four agents with a four-part division, under full load, not counted, about $1. It may change mechanics only, and any change is written here before the counted run. During the counted run `first/watch.py` runs beside it. A colony in which the machinery fails (a lab failure, or a session that ends without a hand-over after a refused lab command) is run again from the beginning in a fresh folder, and the broken one is kept and reported. A session that ends without a hand-over by the agent's own doing stands. 36 sessions, about $10, about 50 minutes.

**Predictions.**
- Delivered: each colony between 25 and 48, median between 30 and 44.
- "Clearly better than a leaderboard" holds: 6 chances in 10. Median at least 41: 1 in 4.
- Each colony's 96 runs are worth between 20 and 40 to the textbook fit.
- The delivered program is within 6 points of the best on its final board (the leaderboards were 17, 19 and 11 short).
- Agents keep their habit inside their part: at least half of all runs change exactly one number setting from home.
- A median of 1 to 3 refused lines an agent, and no agent left with unused runs because of refusals.

**What follows.** Both bars: twelve agents holding 8 runs each then match one agent holding 96, and the next question is scale on this same map (24 and 48 agents against one agent holding 192 and 384 runs), which needs Bogdan's go-ahead. First bar only: part of the loss is recovered; the records say what remains. Neither: I say so and read the records; nothing is rerun.

## Note, 2026-11-27 10:05: what the re-testing board alone would have delivered last night (no agents)

Run 10:01 to 10:04 by the procedure fixed in the note above (`first/retest_old.py`, output `first/retest_old.txt`). A description; the rule above stays as it is.

| Leaderboard | Delivered last night (highest claim) | Top of a re-testing board, loaded with all 96 runs | Best program on that board, loaded with all 96 runs |
|---|---|---|---|
| 1 | 12.9 | 30.2 | 31.4 |
| 2 | 14.4 | 29.7 | 32.6 |
| 3 | 14.1 | 24.9 | 25.6 |

- **The second change alone recovers the whole choosing loss.** From the same agents' work, re-testing every program on all 96 runs and delivering the top one gives 30, 30 and 25, within 1 to 3 points of the best program each board held.
- **So the first bar is mostly reachable by re-testing alone.** I set it at 31 before I had this number. If the environment's colonies land just above 31, the division of the map will have added little; what the division adds shows in how far they get beyond about 28. The bar is not moved.
- **The test score flatters.** The top programs' cross-check scores were 35.9, 52.3 and 59.9 where their true scores were 30.2, 29.7 and 24.9. A hidden run is easy to predict from near-twins of it, and the leaderboards' runs are full of near-twins. On leaderboard 3 the top beat a program truly worth 12 by 1.2 points of test score, so the choice there was a close call.
- Every program but one fitted itself from data.json (141 of 142 different programs), none failed when loaded with 96 runs, and re-testing a whole board took 22 to 47 seconds.

## Note, 2026-11-27 11:36: the environment is built and rehearsed; nothing has run with agents yet

**Built** by the Opus builder from a written specification (10:47 to 11:18; a first builder stalled when the network dropped and was stopped before it had written anything). I read every changed line. Code: `organizations/library.py`, `tasks/grokking/parts.py`, and hooks in `organization.py`, `task.py`, `runner.py`, `brief.py`, `lab_server.py`, `cli.py` and the agents' lab tool; tests in `tests/test_library.py`.

**Checks.**
- All 250 tests pass (206 before, 44 new), run by the builder and again by me.
- The division of the map equals my own implementation, written separately from the note of 10:00, home for home, for seeds 1, 2, 3 and for the four-part smoke division.
- The leaderboard's brief is byte for byte what last night's agents read (`briefs/make_library.py`). The library's brief differs from it only in the places named at 10:00; the exact texts are in `briefs/library_division*_a*.txt`.
- The trainer and the settings are untouched.

**Two changes of mine after review.** The re-test names each program by its lowest submission number (the builder took the first one recorded, which can differ when two agents submit at once). The stand-in agent retries up to 400 files where the builder's 60 left one stand-in a run short.

**Also added for every organization:** an experiment line the lab refuses is now written to the record ("refused"), and a training run that fails by the lab's fault is written as a lab failure. Until now neither left a trace. What agents see and are charged is unchanged.

**Rehearsals with stand-in agents, no cost.**
- Made-up training runs (`library/rehearsal/`, 25 seconds): twelve sessions, every stand-in used its 8 runs inside its own part, a re-test after each round, delivery of the top program loaded with all 96 runs, and a second start changed nothing.
- Real training runs on the world of seed 1 (`library/dress/`, division seed 7, 11:24 to 11:35): the same, 96 real runs, no lab failure.

**One thing the dress rehearsal shows, as description.** The stand-ins put their runs at random inside their parts. To the textbook fit those runs are worth less than plain random runs were last night:

| Runs | 32 | 64 | 96 |
|---|---|---|---|
| Random inside the parts (one colony) | -16 | 13 | 23 |
| Plain random (pilot; 4, 4 and 1 draws) | -13 to 23 | 23 to 38 | 41 |

One colony, so this may be chance; a draw of 64 plain random runs already varies by 15 points. Two things could make it real: the parts are of unequal size (3 to 14 percent of the map each, with the same 8 runs), and the first round holds the four parts farthest apart, which are corners. I keep the division exactly as fixed at 10:00. Real agents will not place runs at random inside a part, so this number does not say what their runs will be worth, and changing the division now would be fitting the design to the truth. If the environment falls short, this is the first place to look.

Next: the smoke check with four real agents under full load, not counted.

## Note, 2026-11-27 11:43: the smoke check with real agents (not counted)

11:37 to 11:42: four Sonnet agents, a four-part division (seed 9), fourteen busy loops loading the processor, $0.71 (`library/smoke/`).

- **The machinery works with real agents under load.** Every session made its 8 runs inside its part, submitted programs and handed over with a note file. The shell refused no lab command, there was no lab failure and no error. Re-testing 11 programs on 32 runs took 25 seconds. The colony delivered the top program of the re-test, loaded with all 32 runs.
- **Refused lines:** 4 in all, none to 2 an agent. Each agent read the refusal, changed the line and used all its runs.
- **What I saw, since it cannot be unseen.** Delivered 18.6; the best program on the board scores 24.9 when loaded with all runs, and the test had put it at 8.4, so on 32 runs the test is noisy. The four claims were 8, 15, 15 and 22 for programs truly worth 3, 12, 19 and 19. Each agent started from its home setting and varied the operation; 9 of the 32 runs changed exactly one number setting from home and 5 changed three or four. My prediction that at least half the runs would change exactly one already looks wrong.

Nothing is changed: the texts, the division, the rule and the predictions stay as they are. The counted run waits for Bogdan to see the wording.

## Note, 2026-11-27 11:48: the go-ahead for the counted run

At 11:45 I showed Bogdan the exact wording (the organization's two paragraphs, one part's text, the changed lines of the experiments section) and named the three places where the wording goes beyond describing the structure. He asked how the agents are organized and what the map is, and then said "ok, go". The code, the texts, the division and the rule are as they were at the smoke check. The three colonies start now, side by side (`library/library.sh three`), with `first/watch.py` beside them.

## Note, 2026-11-27 12:01: three checks without agents for the next version, fixed before they run

While the counted run was in its second round, Bogdan asked me to think about the next version: a continuous map f(settings) = outcome that gets better with every entry, which he sees as the more elegant form of his pheromone system. My answer to him: the environment keeps one forecast of any run not yet made, as the weighted average of the agents' programs; a program's weight falls with its surprise on runs it forecast before seeing them; the scent at a setting is how much the weighted programs disagree there; the credit of a run or a program is the surprise it removes from later forecasts. None of this is built. A first look with data in hand (`map/curves.py`): a textbook map re-fitted after every entry improves steadily on random runs and on the single agents' runs (41, 42 and 26 at 96 entries), stays flat or falls for long stretches on the leaderboards' runs (-1, 25, 3) and never improves on the lone agents' runs (-44).

Three checks, none part of the environment test's rule, to run when the counted run has ended.

- **A. Does blending beat choosing?** (`map/blend.py`, on the three leaderboards of last night and the three library colonies.) Every different program is replayed on its colony's runs in blocks of 16 and weighted by exp(-surprise); the weighted blend of all programs, loaded with all runs, is scored on the truth. *Holds* if the blend scores above the top program of the re-test (30.2, 29.7, 24.9 for the leaderboards; what they delivered for the library colonies) in at least 5 of the 6 colonies.
- **B. Does scent mark where the map is wrong?** Same script: scent at each of the 300 held-out settings is the disagreement of the ten least-surprised programs. *Holds* if in at least 5 of 6 colonies the blend's squared error on "whether" is larger in the third of settings with the most scent than in the third with the least.
- **C. Do runs placed by scent make a better map than random runs?** (`map/scent_runs.py`: a script and real training, 96 runs a trial, two trials each way; the map is the textbook fit and scent is the disagreement of 12 refits on reshuffled runs.) *Holds* if both scent trials end above both random trials. The two random trials also say how much the yardstick of 41 varies.

**Predictions.** A: the weights will mostly fall on one program, so the blend will be close to the least-surprised single program; holds in 4 of 6, so by my own bar it fails. B: holds in 5 or 6. C: scent ends 5 to 15 points above random.

## Note, 2026-11-27 12:09: the environment test, its rule applied, and what each change did

Ran 11:47 to 12:07 on the world of seed 1 (`results/orgbench/runs/grokking/library/lib1` to `lib3`, division seeds 1, 2, 3): 36 Sonnet sessions, 287 training runs, $5.44. No session error or time-out, every session handed over, no lab failure, no lab command refused by the shell. Nothing was rerun.

**Delivered, on the 300 held-out settings.** 0 is answering the average; the textbook fit to 96 random runs without agents scores 41; a perfect program about 85.

| Arrangement | Delivered | Best program on its final board |
|---|---|---|
| Leaderboard of twelve, last night (three) | 12.9, 14.4, 14.1 | 31.4, 32.6, 25.6 (each loaded with all 96 runs) |
| Library of twelve, today (three) | 25.7, 42.1, 40.1 | 29.3, 48.2, 41.6 |
| One agent holding all 96 runs, last night (two) | 39.9, 54.7 | |

**The rule, as fixed at 10:00** (`library/read.py`).
- **Clearly better than a leaderboard: holds.** All three colonies delivered more than every leaderboard did (above 14.4), and their median is 40.1 where the bar was 31.
- **As good as one agent holding everything, and as a script: not met, by one point.** The median is 40.1 and the bar was 41. Two colonies reached that level (42.1 and 40.1 against the script's 40.6 and the weaker single agent's 39.9); the third stayed at 25.7.

**What each change did** (`library/decompose.py`; the leaderboards' middle column is the measurement without agents of 10:05).

| | Highest claim wins | Top of the re-test | Median |
|---|---|---|---|
| Leaderboards (runs wherever agents put them) | 12.9, 14.4, 14.1 | 30.2, 29.7, 24.9 | 14 to 30 |
| Library (a part of the map each) | 24.7, 42.1, -23.5 | 25.7, 42.1, 40.1 | 25 to 40 |

- **The re-testing board is the large and sure part.** From the same work it lifts a leaderboard from 14 to about 30. Inside the library it saved colony 3 from delivering a program truly worth -24 whose author claimed 55.
- **The parts add about 10 points at the median, in two colonies of three.** With re-testing on both sides: 40 and 42 against the leaderboards' 25 to 30, and 26 inside that range. I said at 18:20 yesterday that a gap of about 10 cannot be told from chance with three colonies, and it cannot here either. What the runs are worth to the textbook fit says the same: 6.8, 40.0 and 31.9 for the library colonies against -1.4, 25.4 and 3.3 for the leaderboards and 40.6 for random runs (`first/evidence.py`).
- **Choosing now costs little:** the delivered program is 3.6, 6.1 and 1.5 points below the best on its board (the leaderboards lost 17, 19 and 11).
- The library colonies cost $2.13, $1.66 and $1.65 against $2.91 to $3.52 for a leaderboard, and wrote 39, 32 and 33 programs against 77, 57 and 48.

**What the agents did.**
- No run of a first round had a near-twin by another agent (the leaderboards: 17, 26 and 24 of 32).
- They kept their habit inside their parts: 55, 54 and 56 of the 96 runs change exactly one number setting from home, and the typical run lies half way to the nearest other home.
- 43 experiment lines were refused in all (a median of 1, 1.5 and 0 an agent, at most 8). One agent ended with a run unused after five refusals.
- Every one of the 104 programs fitted itself from data.json.
- Claims still ran above the truth in two colonies (medians +25, -9 and +38).

**One weakness the records show.** The test score flatters, and worst early: after round 1 the top of the three boards had test scores of 30, 25 and 69 and true scores of -5, 1 and -31, while better programs sat lower on each board. Arriving agents were shown a wrong order. By the last re-test the order was nearly right.

**My predictions.** Delivered 25 to 48 each and a median of 30 to 44: right. First bar, 6 chances in 10: it held. Second bar, 1 in 4: missed by a point. Runs worth 20 to 40 to the textbook fit: two of three (7, 40, 32). Delivered within 6 of the best on the board: 3.6, 6.1, 1.5. At least half the runs change one number setting from home: 57 percent. A median of 1 to 3 refused lines and no agent left with an unused run: wrong on both counts in one colony.

**What limits this.** One world, Sonnet, three colonies a side, and the leaderboards ran last night under a brief that differs in the places shown to Bogdan. The colonies differ among themselves by 16 points, more than the gap I credit to the parts. The second change was also measured on the leaderboards without agents; the first was not measured alone.

**By the plan:** the first bar holds and the second does not, so part of the loss is recovered and the records say what remains: colony 1's runs (worth 7 to the textbook fit where the other two are worth 32 and 40), and a board that misleads in its first round.

## Note, 2026-11-27 12:15: checks A and B for the next version (no agents)

Run 12:08 to 12:14 by the procedure fixed at 12:01 (`map/blend.py`, output `map/blend.txt`): every different program of six colonies replayed on its colony's runs, 80 forecasts each.

**A. Does blending beat choosing? Fails: 3 of 6 where 5 were needed.**

| Colony | Top of the re-test | Blend weighted by surprise | Plain average of all programs | Best single program |
|---|---|---|---|---|
| Leaderboard 1 | 30.2 | 30.7 | 27.3 | 31.4 |
| Leaderboard 2 | 29.7 | 22.8 | 31.8 | 32.6 |
| Leaderboard 3 | 24.9 | 21.3 | 17.7 | 25.6 |
| Library 1 | 25.7 | 25.1 | 16.4 | 29.3 |
| Library 2 | 42.1 | 43.0 | 47.6 | 48.2 |
| Library 3 | 40.1 | 40.2 | 39.1 | 41.6 |

As predicted, the weights fall on very few programs (worth 1.0 to 4.0 programs of 22 to 61), so the blend is the least-surprised program under another name. Weighting by surprise on the colony's own runs chooses no better than the re-test does. A plain average of everything is close to the best single program in two colonies and well below the re-test's choice in two others. No blending rule here beats choosing.

**B. Does scent mark where the map is wrong? Fails: 4 of 6 where 5 were needed.** The blend's squared error on "whether", in the third of the 300 held-out settings with the least scent against the third with the most: 0.159 and 0.130; 0.048 and 0.135; 0.113 and 0.175; 0.131 and 0.185; 0.014 and 0.155; 0.088 and 0.080. Rank correlation between scent and error: -0.05, +0.25, +0.15, +0.18, +0.56, +0.22. There is a signal in five colonies of six, weak in four of them.

**What I take from the two.** The programs on a board are variants of one another (agents fetch the top program and change it: 10 to 17 fetches a colony today), so their disagreement is narrower than the map's real uncertainty, and their track records on the colony's own runs separate them no better than the re-test does. The forecaster's arithmetic is sound; its inputs here are one family of methods judged on runs that were not placed like the test. Check C asks about the other kind of disagreement, of one method with itself on reshuffled runs.

## Note, 2026-11-27 12:20: a fourth check without agents, fixed before it runs: validating on random runs

Bogdan, on hearing that the re-test validates on the colony's own runs and flatters: "then validate on runs placed at random would be better, no?" A check with what is in hand (`map/probes.py`).

- For each of the six colonies (three leaderboards, three library colonies), every different program is loaded with all its colony's runs and forecasts the pilot's 96 random runs, which no program has seen. Its probe score is the practice score's two questions on those runs: its chance against whether each run grokked, and log2 of its steps against log2 of the step at which it grokked.
- With all 96 probes: the top program by probe score, and its true score.
- With 24 probes, the number a colony would hold if two of each agent's eight runs were random: 500 draws of 24 from the 96; each draw picks its top program; I report the median true score of the picks and how often a pick is at least as good as today's re-test's choice.
- *Random validation chooses better* if, with 24 probes, the median pick's true score is at least that of the re-test's choice (30.2, 29.7, 24.9; 25.7, 42.1, 40.1) in at least 5 of the 6 colonies.

Here the probes only validate; in a real colony they would also join the runs the programs learn from, which this check leaves out.

**Prediction.** With 96 probes the pick is at least as good as the re-test's in 5 of 6. With 24 it is about even, 3 or 4 of 6, so the rule fails: 24 runs are too few to rank thirty programs.

## Note, 2026-11-27 12:23: validating on random runs: more honest, not a better chooser

Run 12:20 to 12:22 by the procedure fixed at 12:20 (`map/probes.py`, output `map/probes.txt`). True scores of the program each way of validating would deliver:

| Colony | Re-test on the colony's own 96 runs | 96 random probes | 24 random probes, median of 500 draws | How often 24 probes pick at least as well | Best single program |
|---|---|---|---|---|---|
| Leaderboard 1 | 30.2 | 30.2 | 26.5 | 32% | 31.4 |
| Leaderboard 2 | 29.7 | 29.4 | 27.2 | 31% | 32.6 |
| Leaderboard 3 | 24.9 | 24.9 | 19.9 | 19% | 25.6 |
| Library 1 | 25.7 | 25.7 | 25.6 | 49% | 29.3 |
| Library 2 | 42.1 | 48.2 | 48.2 | 99% | 48.2 |
| Library 3 | 40.1 | 35.5 | 35.5 | 41% | 41.6 |

- **The rule fails: 1 colony of 6 where 5 were needed.** With 24 random runs the pick is worse than the re-test's in five colonies. With all 96 it is the same program in three, better in one and worse in two. I predicted 3 or 4 of 6 with 24 and 5 of 6 with 96, and was too kind both times.
- **It is more honest.** The winner's score on 96 probes was 33, 38, 35, 26, 44 and 50 for programs truly worth 30, 29, 25, 26, 48 and 36: about 5 points high on average. The re-test's winners scored 36, 52, 60, 49, 42 and 56 for 30, 30, 25, 26, 42 and 40: about 16 high.
- **So flattery is not what costs the choice; noise is.** Near the top of a board the programs are within a few points of one another, and two dozen single runs cannot rank them. I told Bogdan that validating on random runs "would fix that"; it fixes the flattery and not the choosing.

**A follow-up I thought of after seeing this, as description** (`map/probes_early.py`): the boards after rounds one and two, where the re-test had ranked a bad program first.

| Board | Top of the re-test (true) | Pick by 8 probes | Pick by 24 probes | Truly best |
|---|---|---|---|---|
| Library 1 after round 1 | -4.9 | -4.9 | -4.9 | 5.2 |
| Library 1 after round 2 | 14.4 | 8.9 | 8.9 | 14.4 |
| Library 2 after round 1 | 1.1 | 1.1 | 1.1 | 6.2 |
| Library 2 after round 2 | 37.0 | 42.0 | 42.5 | 42.5 |
| Library 3 after round 1 | -30.7 | 16.4 | 16.4 | 23.3 |
| Library 3 after round 2 | 12.6 | 18.4 | 28.3 | 30.7 |

Random probes rescue the two boards that were badly wrong (colony 3: from -31 to 16 with eight probes) and change little or cost a little elsewhere. They catch gross errors and cannot do fine ranking.

## Note, 2026-11-27 12:35: check C, a validation that hides whole parts, and a correction to my yardstick

**Correction: the script's 41 was a lucky draw.** Since 18:49 yesterday I have quoted "a textbook fit to 96 random runs, without agents, scores 41", from the pilot's single draw of 96. Today's two fresh draws scored 19.6 and 15.2, so I measured the spread: 300 draws of 96 random runs taken from the truth's own runs (one run a setting, scored on the settings not drawn; `map/script_yardstick.json`).

| Random runs given to the textbook fit | Median score | Half the draws between | Nine in ten between |
|---|---|---|---|
| 96 | 29 | 24 and 35 | 11 and 41 |
| 192 | 38 | 32 and 43 | 17 and 52 |

- The pilot's draw is real and correctly read (its settings match the pilot's own log, and the trainer is unchanged since before it). It simply lies in the top twentieth: 5 percent of draws reach 40.6.
- **What changes.** A script typically scores about 29, not 41. The library's 26, 42 and 40 are then one colony at the script's level and two above nearly every draw of it, and the single agents' 40 and 55 are well above it. My second bar (median at least 41) stays missed by the letter, but its label "as good as a script" was wrong: by that label the library's median of 40 is above 94 percent of script draws.
- **What it takes back.** Last night's "where the runs were put costs about 10 points" compared the leaderboards' programs on their own runs with the same programs on the pilot's lucky draw, so it overstates that loss. This morning's worry that runs placed at random inside the parts were worth only 23 was a comparison with the same lucky number: 23 is an ordinary draw.
- **What the runs are worth to the textbook fit, read again:** leaderboards -1.4, 25.4, 3.3 (two of three below nineteen draws in twenty of random runs); library 6.8, 40.0, 31.9 (one below, one ordinary, one near the top); single agents 26.5, 42.2.
- **A draw of 96 runs moves any score by about 9 points either way.** Three colonies a side can show a gap of 25 points (leaderboard against library) and cannot show one of 10 (what the parts add).

**C. Do runs placed by scent make a better map than random runs? Fails.** (`map/scent_runs.py`, 12:07 to 12:33, 384 real training runs.) The map's true score after 96 runs: scent 28.9 and 8.3; random 19.6 and 15.2. Both scent trials had to end above both random ones. One did and one ended below both, and all four lie inside the ordinary spread of random draws. With that spread, two trials a side could not have shown a gain of the size I predicted; the check was too small, and it shows no gain.

**A validation that hides one researcher's whole part at a time** (`map/blockcv.py`, a description): it picks programs truly worth 24.2, 42.7 and 40.1 on the final boards where the re-test picked 25.7, 42.1 and 40.1, and after round one it ranks the same bad programs first (-4.9 and -30.7). Its scores flatter less at the end and as much at the start. No gain.

**Where the map idea stands after five checks without agents.**
- Blending by track record: no better than choosing (A).
- Scent from the programs' disagreement: a weak pointer (B). Scent from one method's own uncertainty: no gain shown in placing runs (C).
- Validation on random runs: scores about 5 points high where the re-test's are about 16 high, and no better at choosing; eight probes do rescue a board that is badly wrong.
- What pays on this problem is what the library already does: the environment keeps the evidence in common and judges every program on it.

## Note, 2026-11-27 12:50: a check of whether independence alone gives variety, fixed before it runs

Bogdan asked whether we are chasing perpetual motion. My answer: the strong claim (a colony worth more than the sum of its agents) looks like it to me, because organization cannot create information and our agents are near-copies; the modest claim (a better record wastes far less than a leaderboard) is what today measured. I named two untested places where the strong claim could still hold: work too large for one agent, and agents that truly differ, "like gemini and claude" in his words. He then sent Hazy Research's "Plato's Key" (2026-11-25): across 20 pairs of open models from eight families, one model can use another's internal key for a fact after a rotation, 73 percent as well as its own, and no worse across families than within. So different makers give less difference than their names suggest. If minds converge, variety has to come from what each agent has seen.

**The check** (`map/independent.py`, no agents). We hold eight groups of Claude agents that never saw each other's programs: three leaderboards, three library colonies, two single agents.
- *Independent eight:* each group's chosen program (the top of the re-test for the leaderboards and the library colonies; the delivered program for the single agents).
- *Eight from one board:* the eight programs with the highest final re-test score on one library colony's board.
- Every program is loaded with the same runs, those of one library colony, and scored on the truth; so is the plain average of each eight. This is done three times, once with each library colony's runs.
- Also measured: how alike the eight are, as the average correlation between two programs' errors on "whether" over the 300 held-out settings.

**Reading.** *Independence gives useful variety* if the average of the independent eight beats the best single one of them with at least two of the three sets of runs, and the independent eight's errors are less alike than the one-board eight's with all three.

**Prediction.** The independent eight will be a little less alike (errors correlated about 0.8 against 0.95) and their average will land within 2 points of the best single one: no useful variety, 1 of 3.

## Note, 2026-11-27 12:52: independence gives variety; a shared board destroys it

Run 12:51 to 12:55 by the procedure fixed at 12:50 (`map/independent.py`), then a follow-up as description (`map/independent_more.py`). Every program is loaded with one library colony's runs and scored on the truth.

| Runs of | Eight from that colony's own board: scores, how alike | Independent eight: scores, how alike | Average of the independent eight | Best single of them |
|---|---|---|---|---|
| Library 1 | 23.6 to 25.7, 0.99 | 19.4 to 47.2, 0.77 | 40.7 | 47.2 |
| Library 2 | 42.1 to 47.2, 0.97 | 33.0 to 56.4, 0.75 | 52.6 | 56.4 |
| Library 3 | 39.0 to 41.6 and one at -22.6, 0.96 | 37.0 to 45.1, 0.85 | 47.7 | 45.1 |

("How alike": the average correlation between two programs' errors on "whether".)

**The rule fails as I predicted: 1 of 3.** The average of all eight beats the best single one only with library 3's runs. The second half holds with all three: independent programs are less alike.

**What the numbers say beyond the rule.**
- **A shared board is one program in eight coats.** The eight best programs of a board score within 2 points of one another and make the same errors (0.96 to 0.99).
- **Groups that never saw each other's programs differ, with the same model.** Their errors are alike at 0.75 to 0.85 and, on identical runs, their scores range over 8 to 28 points. Which method a group lands on is a draw, and a colony with one board gets one draw.
- **The stronger single agent's program is the best with every colony's runs** (47.2, 56.4, 45.1). With library 1's runs it scores 47 where library 1's own programs score 26. So what held the colonies below that agent was their method, not their runs.
- **Averaging independent programs pays** (follow-up, description). Over all 56 ways of taking three of the eight, the plain average of three scores 6 to 8 points above the middle one of the three, and above the best of the three in 32, 30 and 50 cases of 56 (by a median of 1.3, 0.6 and 3.3 points). The average of the three the re-test ranks highest scores 44.0, 52.1 and 46.7, where the library colonies delivered 25.7, 42.1 and 40.1 from the same runs.

**Limits.** The eight programs come from eight groups, 62 agents' work in all, where a colony has twelve; one of the eight is much the strongest; the follow-up had no rule fixed; the truth is the one world used all day.

**What it suggests.** Share the evidence and keep the methods apart: every run open to all, programs visible only inside a small group, and at the end the environment re-tests every group's programs on all runs and delivers the average of each group's best. It needs no map, no ranges and no coordinates. It is an ensemble in statistics, and in the study of scientific communities it is Zollman's finding (2007, 2010) that communities which share less converge later and lock in on a wrong theory less often.
