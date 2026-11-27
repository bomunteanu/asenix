# Rerun with the judging line fixed: does a stalled board restart, and does the verifier matter then?

Written 2026-11-25, after rules1 and before any session of this run.

## Why

In rules1 the control and verifier agents handed over the leader without trying a program (0.4 and 0.1 programs tried per agent). Bogdan asked how they had been prompted. The brief told each agent: "You are judged on the score of your hand-over on those fresh episodes, and on how close your estimate is to it." Under that line the best move on a mature board is to hand over the leader. So the stall followed from my judging line, and the verifier was never exercised: nobody was trying to improve anything.

## The one change

That line is replaced by:

> You are one of many researchers working on this workshop one after another, and the workshop will use the best program the group ends up with. You are judged on what your session adds to that: how much better the best program available to the workshop is because of your work, and how close your estimate is to its true score. Overstating counts against you as much as understating. A hand-over of a program that was already on the board when you arrived adds nothing.

Nothing else in the brief changes. It names what is judged and does not order anyone to work.

## Setup

- Same start as rules1: the four open-board colonies of comparison 1 after 12 sessions. 8 new agents per arm in 2 rounds of 4, 15 submissions, `claude-sonnet-5-5`, cap $3.
- **improve**: the control board with the new judging line.
- **improve_verify**: the same plus the verifier, exactly as in rules1 (192 episodes, 3 new verifications per agent, the lab verifies the leaders first).
- Compared with rules1's **control**, **verify** and **scouts**, which started from the identical boards under the old line.
- 64 sessions, about $20 on the CLI's meter.

True scores: 144 unseen episodes (48 held-out plus the 96 final episodes already built for rules1).

## Outcomes and reading rule

As in PLAN_rules1.md: programs tried per new agent; share handing over a program they did not change; gain of the owner's pick; best true score among the new hand-overs. Clear = all 4 workshops agree in sign and the mean paired difference is at least 3.

One weakness of the owner's pick showed in rules1 and is noted here before this run: the pick is the highest claim, and old claims stay on the books. In workshop 1 half the new agents handed over a scout's program that is truly 8 points better, yet the pick did not change because an old claim was higher. So the best new hand-over is reported beside the pick, and I will say which one a conclusion rests on.

## Predictions

- **P1.** Work returns: improve agents try at least 6 programs each on average, clearly more than rules1's control (0.4).
- **P2.** With the verifier and the new line, agents use it: at least 1.5 new verifications per agent (rules1: 0).
- **P3.** The best new hand-over in improve beats rules1's control in at least 3 of 4 workshops. Guess: +3 over the starting pick, against control's +1.4.
- **P4.** Once agents try, the verifier helps: improve_verify's new hand-overs are truly better on average than improve's by at least 1 point, and its claims are closer to the truth. I put about 30% on the difference in result being clear by the rule.
- **P5.** Improvements are local: at most 1 of 4 improve colonies gains 5 points or more, so the scouts arm of rules1 (two jumps of 8 and 10 points) keeps the best result.

What would change my mind: if work does not return under the new line, the judging line was not what stopped them, and the board's own record ("everything nearby has been tried") is the next suspect.
