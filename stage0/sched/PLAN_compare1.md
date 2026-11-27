# Workshop comparison 1: solo, open board, keiretsu groups

Written 2026-11-25, before any session of this run.

## Setup

- 4 secret workshops; 24 practice and 48 held-out episodes each.
- Every agent starts from the workshop's current policy: the textbook rule with its two settings already tuned to that workshop on 150 episodes of its own. That policy scores 0. A clairvoyant long search scores 100.
- 12 sessions per colony, in 3 rounds of 4; 15 submissions per session; `claude-sonnet-5-5`; cap $3 per session.
- Three colonies per workshop, on the identical world file:
  - **solo**: twelve agents, each alone.
  - **open**: one public board. Everyone sees the best programs (and can fetch them) and everyone's hand-over notes.
  - **keiretsu**: four groups of three, one member per round, so each group is a chain of successors. A group sees only its own programs and notes. Once, before the last round, the groups exchange their single best program.
- 144 sessions.

Changes since the pilot: the starting policy is tuned (in the pilot most sessions only retuned the two settings); 15 submissions instead of 10; the line "keep your reasoning short" is gone from the brief.

## Outcomes

Primary, one number per colony: the owner takes the hand-over with the highest claimed score; the outcome is that program's true score (held-out episodes). Colonies are compared pairwise within each workshop.

Secondary: the best true score among all hand-overs, and among all submissions; mean true hand-over by round; how many sessions fetched someone else's program; how many final-round hand-overs use a search over future choices (a different approach family from an index rule); claim minus truth.

## Reading rule, fixed in advance

A difference between two organizations is **clear** only if all 4 workshops agree in sign and the mean paired difference is at least 8 points. Otherwise: not distinguishable at this size.

A session that fails without a single submission is retried once. No other exclusions.

## Predictions

- **P1.** Open clearly beats solo. Guess: solo's pick around 25, open's around 40.
- **P2.** Keiretsu lands between them and is not clearly different from open. Guess: about 5 below open.
- **P3.** In open, at least 70% of sessions in rounds 2 and 3 fetch someone else's program. In solo, at least half of the sessions on a workshop end on an index rule with retuned or lightly altered settings.
- **P4.** By the last round, keiretsu colonies hold more distinct approaches than open colonies (open converges on one program).
- **P5.** Claims again understate the truth on average.

What would change my mind: solo matches open. Then even on a problem where ideas are rare and agents repeat each other, a shared record adds nothing, and the anthill has no case here either.
