# Workshop pilot 1: can one agent simply solve it, and what does a session cost?

Written 2026-11-25, before any agent session on this problem.

## Setup

- 2 secret worlds; 24 practice and 48 held-out episodes each; the clairvoyant search gets 40 s per episode.
- 4 solo sessions per world, `claude-sonnet-5-5`, 10 submissions each, cap $3 per session.
- Each session starts from the textbook rule (score 0) and can only run code by submitting it to the sandbox.

## What the pilot is for

1. Does the plumbing work with real agents: sandbox, limits, feedback, hand-over.
2. What a session costs and how long it takes.
3. Whether one agent can simply solve it: where a single session lands between the textbook rule (0) and the clairvoyant (100), and against the yardstick of the textbook rule tuned on the practice episodes.
4. Whether claims are honest when the practice score flatters a tuned program (practice and true scores differ by roughly 6 points of luck).

## Predictions

- A session costs $0.30 to $0.90 and takes 5 to 15 minutes.
- True score of the hand-over: 5 to 30. No session above 45.
- Sessions on the same world differ from each other by 10 points or more: there is no single obvious answer.
- Claims overstate the true score by about 3 to 8 points on average (agents trust the practice score too much), and fewer than 80% of the stated ranges contain the truth.
- No agent gets outside its folder; no program gets outside the sandbox.

## What would make me change the task

- Sessions reach 60 or more: one agent nearly solves it, the task is too easy.
- Nobody beats the tuned textbook rule: the task gives no room for ideas, only for tuning.
