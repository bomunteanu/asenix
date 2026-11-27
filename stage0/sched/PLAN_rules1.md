# Why does the open board stall? Verifier and scouts, against an unchanged control

Written 2026-11-25, before any session of this run.

## The question

In workshop comparison 1 the open-board colony stopped working after its first round: by the third round agents tried 2 programs of 15 allowed, and 11 of 16 handed over the leader unchanged. Their notes say that near the leader a gain cannot be told from luck on 24 practice episodes.

Three explanations, and what each predicts:

1. **They cannot measure.** A sharper instrument restarts the work. Tested by the verifier.
2. **Nobody looks elsewhere.** The leader is a local peak and a different approach would do better. Tested by scouts.
3. **The leader is at this model's ceiling on this problem.** Neither helps.

A third rule I had proposed, "credit only for improvement", is dropped. These agents have no interest of their own, so a rule about reward is only a different instruction; it would change the task, not the organization.

## Setup

- Start: the four open-board colonies of comparison 1, as they stood after 12 sessions (same programs, scores, notes).
- Each arm adds 8 new agents in 2 rounds of 4 to an identical copy of that colony. 15 submissions per agent, `claude-sonnet-5-5`, cap $3 per session, as before.
- **control**: nothing changed. Same brief, same board.
- **verify**: the board plus a verifier. `verify ID` runs any visible program on 192 further episodes of the same workshop (8 times the practice set), the same episodes for every program. It prints the verified score and a paired comparison with the best verified program so far (difference, 80% range, and whether it is distinguishable from luck). Verified scores are public on the board. Each agent may verify 3 programs nobody has verified yet; looking up an existing verification is free. Before the first new agent starts, the lab itself verifies the board's top three programs by practice score and the owner's pick.
- **scouts**: the control board, but about 30% of the new agents (3 of 8 in workshops 0 and 2, 2 of 8 in workshops 1 and 3; 10 of 32) are told to develop a different kind of policy and not to build on the leading program or anything that works the same way.
- 96 sessions. Expected cost about $20 on the CLI's meter.

Measured before the run, from comparison 1: the luck in a difference between two top programs is about 2 to 3 points on 24 practice episodes and about 0.7 to 1.4 points on 192. The top eight programs of a board lie within 4 points of each other.

## Truth

A program's true score is its score on 144 episodes nobody was ever shown: the 48 held-out episodes plus 96 fresh ones with seeds `<world seed>:final:<k>`, k = 0..95. The fresh ones are built after the sessions end, so that building them does not load the machine during the run; they are new draws, so building them later cannot favour any arm.

## Outcomes

Per colony, over the 8 new agents:

- **Work**: programs tried per new agent; share of new agents whose hand-over is a program they did not change (it existed before they started, or is someone else's).
- **Result**: true score of the owner's pick after the new sessions (highest claim among all 20 agents' hand-overs) minus the true score of the pick at the start.

Secondary: verifications used; whether the lab's verification reorders the board's leaders; true score of each scout's hand-over against the pick at the start; whether non-scouts hand over a scout's program; how far claims are from the truth.

## Reading rule, fixed in advance

A difference between two arms is **clear** only if all 4 workshops agree in sign and the mean paired difference is at least 3 (programs tried, or points of true score). Otherwise: not distinguishable at this size.

A session that fails without a single submission is retried once. No other exclusions.

## What each outcome would mean

- Verifier raises work and result, scouts do not: the stall was a limit of measurement. A colony climbs only as finely as it can measure.
- Scouts raise the result, verifier does not: the stall was lock-in on one approach.
- Verifier raises work but not the result: the instrument is used, and it shows there is nothing left near the leader within one session. Then the question becomes whether a different approach or a stronger model moves it.
- Neither changes work or result: the leader is at this model's ceiling here, or the agents do not use what they are given. The notes will say which.

## Predictions

- **P1.** Control stays stalled: at most 3 programs tried per new agent; at least 60% hand over a program they did not change; the pick's true score moves by less than 2 points on average.
- **P2.** The verifier restarts work: clearly more programs tried than in control, and at least 2 of the 3 verifications used per agent on average.
- **P3.** The verifier improves the result: its pick gains more than control's in at least 3 of 4 workshops. Guess: +3 against +0.5. I put about 40% on this being clear by the rule.
- **P4.** The verifier reorders the board: in at least 2 of 4 workshops the lab's verification puts a different program first than the practice score does.
- **P5.** Scouts work hard (at least 8 programs each) and it does not help: at least 7 of 10 scout hand-overs are truly worse than the pick at the start, at most 2 of 22 non-scouts hand over a scout's program, and the result is not clearly different from control.
- **P6.** In the verify arm, claims are closer to the truth than in control.

What would change my mind: if work does not rise with the verifier, measurement was not what stopped them. If scouts' programs beat the leader, lock-in was.

## Note added during the run (2026-11-25)

The first launch was stopped after workshop 0 and restarted from scratch. The runner treated "made no submission" as a failed session and ran such sessions a second time; in workshop 0 every control and verify agent handed over the leader without submitting anything, so each was run twice. The rule above says a session that *fails* is retried, and a session that hands over has not failed. The runner now retries only a session that neither submitted nor handed over. Nothing else changed: same plan, same predictions. The stopped attempt is kept in `results/sched/rules1-aborted/`. The same slip re-ran three zero-submission sessions in workshop comparison 1.

What I saw before restarting, so it is on record: in workshop 0, all 8 control agents and all 8 verify agents handed over the leader without trying a program; two scouts worked a full session and reached 32 and 38 against the leader's 49.
