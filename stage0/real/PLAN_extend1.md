# Extension 1: does herding on the leader stall, and does sending 30% elsewhere help?

Written 2026-11-25, before any session of this run was launched.

## Why this and not the planned three-arm run

A free screen with scripted agents (`screen_spread.py`) found no cost of herding in these puzzles: at colony sizes from 8 to 128 sessions, three levels of agent carefulness, and a puzzle variant where the trap and the best region use the same dials, sending 30% elsewhere or spreading by a quality signal ended within about 0.05 of herding, with no consistent sign. A 192-session paid run could not resolve differences that small. This smaller run tests the premise directly.

## Setup

The four numbers-board colonies of comparison 1 (8 sessions each) are carried on for 8 more sessions (rounds 5 to 8, two sessions per round), three ways, each from the identical state after round 4:

- **numbers**: the same plain board, nothing else changed. The herd.
- **lines**: the board groups everything tested into lines of work (configurations within 8 dials of each other) and shows each line's two best measurements and how many researchers and tests went into it. Free choice.
- **lines30**: the same lines board, and about 30% of sessions (3 of 8 in worlds 0 and 2, 2 of 8 in worlds 1 and 3, positions fixed by the run tag) are told to scout: do not build on line 1, build on another line or their own start.

96 sessions, `claude-sonnet-5-5`, 40 tests each, noise sd 3, cap $0.40 per session.

## Outcomes and reading rules, fixed in advance

- **Stall (numbers arm only):** mean hand-over, distance left to the optimum, round 8 against round 4 (0.46), mean over the four worlds. Improves by less than 0.05: herding stalls. Improves by 0.10 or more: it does not. In between: unclear. Scripted herds on the same worlds improve by about 0.19 over these rounds.
- **Between arms:** the owner's pick over all 16 sessions (hand-over with the highest claim). A difference is clear only if all 4 worlds agree in sign and the mean paired difference is at least 0.10.
- **Behaviour:** share of sessions whose hand-over is within 8 dials of the leading configuration at the moment they started; whether scouts complied.

## Predictions

- **P1.** The herd does not stall: improvement of 0.10 to 0.18, ending around 0.30 to 0.35.
- **P2.** With the lines board and free choice, agents still build on line 1 (at least 80% of sessions), and the result is not distinguishable from the plain board.
- **P3.** Scouts comply (at least 80% hand over something more than 8 dials from the leader). The colony ends no better than the herd, most likely a little worse (0 to 0.05). Not distinguishable at this size.

What would change my mind: the herd stalls, or lines30 clearly beats numbers. Either would mean real agents get stuck where scripted ones do not, and the larger spread-out experiment becomes worth paying for.
