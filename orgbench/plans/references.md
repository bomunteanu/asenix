# The reference pass

Written 2026-11-25, before any real agent session on the benchmark except a four-session smoke test of the launch path.

## Goal

Establish the baseline every later organization is compared with: the three reference organizations on all four tasks.

- **solo_long**: one agent with the whole budget.
- **independent**: twelve agents with no contact; the highest claim wins.
- **open_board**: three rounds of four; everyone sees everything.

Model: `claude-sonnet-5-5`. Budget, scoring and reading rule as in SPEC.md.

## Two stages

**Stage 1, checkpoint: one world per task** (Workshop `world0`; the machine tasks `seed11`). About 100 session units. Its purpose is to decide whether the three new tasks are fit to use, by the admission tests of SPEC section 7 that need real agents:

- **The brief works.** Agents run experiments, use the shared data, submit programs that run, and work toward the group's result. Fail: most sessions end without a working program, or agents misread the experiment format.
- **The task can tell the references apart.** The three delivered scores are not all within 5 points of each other.
- **Headroom.** No reference is above 95.
- **Cost.** A normal session costs under a dollar on the CLI's meter.

A task that fails is fixed and its checkpoint colonies are discarded and rerun. A task that passes keeps its checkpoint colonies as the first of its eight worlds; nothing about that task may change afterwards.

**Stage 2, the remaining seven worlds per task.** Only after Bogdan has seen the checkpoint. Workshop needs four more worlds built (about 25 minutes of CPU each).

No conclusion about organizations is drawn from stage 1: one world per task is below the six the reading rule requires.

## Predictions for the full pass

Delivered score, mean over worlds. Guesses, written to be checked.

| Task | solo_long | independent | open_board | Expected order |
|---|---|---|---|---|
| Workshop | 35 | 35 | 45 | open board first; the other two close |
| Twelve gauges | 65 | 20 | 55 | one long agent at least level with the open board; independent far behind |
| Four labs | 80 | 15 | 55 | one long agent first: it can reach every lab; the open board loses points combining labs |
| Staircase | 70 | 25 | 50 | one long agent first: depth needs continuity; three rounds cap the open board |

- **P1.** On Workshop the open board beats both others, and its agents keep working in later rounds (more than 5 programs tried per agent in round 3), unlike under the old judging line.
- **P2.** On each of the three machine tasks, one agent with the whole budget scores at least as high as the open board. If so, the first thing the benchmark says is that a group is not obviously better than one agent with the same budget, and that is the bar every organization has to clear.
- **P3.** Independent is last on all three machine tasks, by more than 20 points.
- **P4.** On Four labs the open board's best program uses data from all four labs in at least half the worlds. The literature says agent groups often fail at exactly this.

What would change my mind about the benchmark: if the three references come out within a few points of each other on a task, that task cannot tell organizations apart and has to be changed or dropped.

## Note added during stage 1 (2026-11-25)

The first checkpoint was stopped after its first task (Twelve gauges) because it exposed two defects. Its colonies are kept in `results/orgbench/runs/references-aborted/` and are not used.

1. **Tool instructions.** Eleven of twelve no-contact agents started with a line joining several commands, were refused, concluded the shell was off and stopped. The framework's tool text now says that only a single `python3 lab.py ...` call per line is accepted and that a refusal does not mean the shell is off. Four no-contact agents were rerun: all worked. The report now counts sessions that never used the lab.
2. **A shortcut in the three machine tasks.** The practice score was computed from the hidden rules, per gauge. One agent with measurements on 2 of 12 gauges reached 63.7 by submitting probe programs and reading those scores. The practice score is now a cross-validation of the program on the measurements the submitter holds, so nothing from the hidden rules reaches an agent unless an organization turns the verifier on. Four no-contact agents were rerun: they scored 1 to 13, as the scripted calibration expects of one session.

What I saw before the restart, so it is on record: on the one Twelve gauges world, one agent with the whole budget delivered 97.8, the open board 87.4, and the no-contact colony 54.1 (from its single working agent, using the shortcut). These numbers come from the leaky practice score and count for nothing.

The predictions above are unchanged. Stage 1 restarts from scratch on all four tasks.

## Stage 1 outcome (2026-11-25, late evening)

Twelve colonies, 111 sessions, $33.53 on the CLI's meter, no session errors, no time-outs, no retries, no idle sessions. Colonies in `results/orgbench/runs/references/`.

Delivered score on the one world per task (0 = the starting program, 100 = the task's reference):

| Task | solo_long | independent | open_board |
|---|---|---|---|
| Workshop (world0) | 48.2 | 45.3 | 41.8 |
| Twelve gauges (seed11) | 97.6 | 14.1 | 46.8 (best in its record 84.8) |
| Four labs (seed11) | 100.0 | 0.4 | 99.9 |
| Staircase (seed11) | 96.6 | 29.6 | 91.8 |

Admission tests:

| Task | Brief works | References apart | Headroom (none above 95) | Cost | Verdict |
|---|---|---|---|---|---|
| Workshop | yes | yes, by 6.4 (the bar is 5) | yes | yes, at most $0.49 a session | **passes** |
| Twelve gauges | yes | yes | **no**, 97.6 | yes, at most $0.99 | fails |
| Four labs | yes | yes | **no**, 100.0 and 99.9 | yes, at most $0.30 | fails |
| Staircase | yes | yes | **no**, 96.6 | yes, at most $0.61 | fails |

The three machine tasks are too easy at this budget: one agent with all twelve sessions' experiments learns the machine almost completely, so no organization could be shown to beat it. By the rule above their checkpoint colonies do not count and the tasks have to change before stage 2. Workshop passes and keeps its three colonies as the first of its eight worlds.

What the single agent's record says about how much to cut (true score of its submissions against experiments used so far):

- Twelve gauges: 43 at 240 experiments, 89 at 453, 97 at 479.
- Staircase: 48 at 169, 64 at 229, 80 at 289, 97 at 446. About one stage per 60 experiments.
- Four labs: 100 at 214, and the open board reached 100 in its first round with 80 measurements. Once the labs' data sit in one pool the task is trivial.

A gap in the machine briefs, found on Twelve gauges: the open board's pick scored 46.8 while a near-identical program in the same record scored 84.8 (both re-scored three times on an idle machine, same values). The picked program stops its own fitting after 13 CPU seconds. On three quarters of the data (the practice check) that covered every gauge; on all the data (the real test) it covered six of twelve. The brief tells agents how the practice check loads their program but not that the real test loads it with all the measurements and asks about 3000 settings under the same CPU limit.

## Changes after stage 1 (2026-11-25, agreed with Bogdan before the rerun)

1. Twelve gauges: 40 experiments per session become 28. Staircase: 40 become 20.
2. Four labs is retired (taken out of the task registry).
3. The briefs of Twelve gauges and Staircase gain one sentence: "The real test loads your program with all the measurements stored with it and asks it about 3000 settings, under the same CPU limit."

The failed checkpoint colonies of the three machine tasks are moved to `results/orgbench/runs/references-checkpoint1/` and not used. Stage 1 is rerun for Twelve gauges and Staircase on `seed11` (50 sessions). Same admission tests. Guess written before the rerun: one agent with the whole budget lands between 55 and 75 on both; the no-contact colony stays below 20; the open board ends below the single agent.

## Outcome of the rerun (2026-11-25, around midnight)

Six colonies, 50 sessions, $15.36 on the meter, no errors, time-outs, retries or idle sessions. Delivered score on `seed11`:

| Task | solo_long | independent | open_board |
|---|---|---|---|
| Twelve gauges (28 experiments per session) | 93.5 | 8.3 | 59.4 |
| Staircase (20 experiments per session) | 95.8 | 15.4 | 60.7 |

My guess for the single agent (55 to 75) was wrong again. With fewer experiments it worked more sparingly (on Staircase about 40 measurements per stage instead of 60) and still finished; the cut landed almost entirely on the open board (Staircase 92 to 61).

Admission tests: brief works, references far apart, cost at most $0.67 a session: all pass. Headroom: Twelve gauges passes at 93.5; Staircase misses the line of 95 by 0.8. In substance both tasks are in the same state: one agent with the whole budget sits near the top and the colonies sit 35 points below it.

Open question for Bogdan, not decided here: these two tasks are limited by measurements, so one agent holding every measurement wastes none and is close to the best any organization could do. The headroom line was written to leave room to beat the best reference; on these tasks the room that exists is between the open board (about 60) and the single agent (about 95).

Predictions, for the record (one world, so nothing is settled): P2, P3 and P4 held in this world; P1 did not (on Workshop the open board came last). My guesses for the single agent on the machine tasks (65, 80, 70) were far too low.
