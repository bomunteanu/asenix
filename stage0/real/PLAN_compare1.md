# Comparison 1: does a shared board help real agents, and which board?

Written 2026-11-25, before any session of this run was launched.

## Setup

- 4 secret worlds, `deceptive` family, measurement noise sd 3.
- 3 arms on each world. Every arm gets the same world and the same 8 starting configurations.
- 8 sessions per arm per world, 40 tests each (320 tests per colony), in 4 rounds of 2.
- Agents: Claude Code, `claude-sonnet-5-5`, able to run only `python3 lab.py ...`. Cap $0.40 per session.
- 96 sessions in total.

Arms:

- **solo**: no board.
- **numbers**: board of the 10 configurations with the best single measurement anyone has seen.
- **rich**: board of the 10 findings and hand-overs with the highest claimed estimate, each with its 80% range and note.

Change since the pilot: the rich board now also shows hand-overs (in the pilot each agent recorded only one finding, at the end).

## Outcome

Primary, one number per colony: the owner takes the hand-over with the highest claimed estimate; the outcome is that configuration's true distance left to the optimum (0 = optimum, 1 = typical random configuration). Arms are compared pairwise within each world.

Secondary: the best hand-over in hindsight; the mean of the last round's hand-overs; claim minus truth and how often the 80% range holds the truth; how far the top board entry overstates the truth; how many later-round sessions re-test a configuration someone else already tested.

## Reading rule, fixed in advance

Four worlds are too few for a significance test. A difference between two arms counts as **clear** only if all 4 worlds agree in sign and the mean paired difference is at least 0.10. Anything else is reported as "not distinguishable at this size".

A session that fails without using a single test is retried once. No other exclusions. A colony with fewer than 6 hand-overs is reported but flagged.

## Predictions

- **P1.** Both boards clearly beat solo. Guess: solo about 0.65, boards 0.40 to 0.50.
- **P2.** Rich is a little better than numbers, by less than 0.10: not clear at this size.
- **P3.** In the numbers arm, at least half of the sessions in rounds 2 to 4 re-test a board configuration before building on it, so their claims stay honest: mean absolute error of hand-over claims at most 4 points.
- **P4.** The top entry of the numbers board overstates the truth by 4 points or more on average; the top entry of the rich board by less than 2.

What would change my mind:

- Solo matches the boards: sharing does not matter at 8 sessions of 40 tests.
- Numbers clearly beats rich, or matches it with P3 true: capable agents re-test what they read, so a careful record adds little over raw numbers at this noise level. That would contradict the toy, where ants believed the board.
