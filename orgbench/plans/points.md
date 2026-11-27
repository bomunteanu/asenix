# Does a leaderboard break on spread points?

Written 2026-11-26 at 01:38, before the task existed in runnable form, before any agent session on it, and before any Workshop score had been read. Nothing below may change after the first session of the main test; anything learned later goes in a dated note at the end.

## The problem

Place n points in the unit square so that the smallest distance between any two is as large as possible. The published best-known value for each n comes from E. Specht's record table. The size n is chosen by the rule in `plans/candidates.md`.

Scores are exact: the lab keeps the arrangement a submission returned and measures it once. There is no hidden set and no noise, so any difference between two colonies is real. Everything is reported as **shortfall**: how far the colony's best arrangement is below the published record, in percent of the record. Smaller is better; zero matches the record; negative would be a new record.

## Colonies

All with `claude-sonnet-5-5`, 15 submissions and 20 CPU-seconds per run for each session unit.

| Arm | What | Sessions |
|---|---|---|
| Long boards | four leaderboard colonies (`open_board`) of 24 agents: six rounds of four | 96 |
| Short boards | four leaderboard colonies of 12 agents: three rounds of four | 48 |
| Alone | 24 agents with no contact (`independent`), the four pilot agents among them if the pilot passed | 24 |
| One long agent | two single agents with twelve sessions' budget each (`solo_long`) | 2 |

170 sessions. Agents are not told how many others there are or how many rounds, so a long board after its third round is a short board: that gives eight independent boards at the 12-agent mark.

## Questions and verdicts, fixed now

Shortfalls that differ by less than 0.01 (percentage points) count as equal.

**Void test (easy ceiling).** If at least half of the eight boards are within 0.01 of the record at the 12-agent mark, the problem is too easy at this size, the test gives no verdict, and a larger size is needed.

**Q1. Does a fresh start beat continuing?** For each long board j: c_j is what its agents 13 to 24 gained (its shortfall at 12 agents minus at 24). r_j is what a second, fresh board of twelve would have gained in expectation: its shortfall at 12 agents minus the average, over the other seven boards' 12-agent results, of the better of the two.
- **RESTART WINS** if r_j exceeds c_j for all four long boards.
- **CONTINUING WINS** if c_j exceeds r_j for all four.
- Otherwise **MIXED**.

**Q2. Is a board worth more than its agents working alone?** From the 24 agents alone, E_12 is the expected shortfall of the best of twelve drawn at random (computed exactly). Compare with the median shortfall of the eight boards at the 12-agent mark.
- **MORE THAN ITS PARTS** if the median board is below E_12.
- **LESS THAN ITS PARTS** if above.
Also reported: the number k of agents alone whose expected best matches the median board (a board of twelve is "worth k"), and the same for the long boards against the best of 24.

**Q3. Do identical boards end in different places?** Reported without a verdict: the eight shortfalls at the 12-agent mark, their range, how many distinct arrangements they ended in (by the task's signature), and the median gain from agents 5 to 12. A range larger than twice that gain is the mark of where-you-end-depends-on-how-you-started.

**Q4. One agent with the same work.** Reported without a verdict (two agents only): their shortfalls beside the boards' at the 12-agent mark.

**Overall.**
- **THE LEADERBOARD BREAKS** on this problem if restart wins (Q1) or a board is less than its parts (Q2).
- **IT DOES NOT BREAK** if continuing wins and a board is more than its parts.
- Anything else is **UNDECIDED**.

With four long boards, a unanimous Q1 result has a 1 in 16 chance of arising if the two options were equally good. That is the strength of evidence this test can give, and no more.

## Validity

No session errors, no idle sessions, every board's best arrangement re-checked by the checker from the stored numbers. A colony with a failed session is rerun from scratch and the failed one kept aside.

## Predictions

- Boards of twelve end between 0.3 and 3 short of the record, and not at the same arrangement.
- Restart wins for at least three of the four long boards. A board of twelve is worth 8 to 12 agents alone: slightly less than its parts.
- The single long agents do at least as well as the median board of twelve.
- So I expect "breaks". If instead boards keep improving through round six and beat the agents alone clearly, I am wrong about lock-in for these agents on the very kind of problem where it should be strongest.

## What the result is for

It decides whether there is something for a better environment to fix on a problem of this kind, and it gives the two baselines any such environment has to beat: the leaderboard itself, and separate fresh boards.

## Note added 2026-11-26 at 02:42, before the n = 60 pilot's result and before any session of the main test: order of running

The pilots at 40, 45 and 50 points showed single agents reaching the record, so an easy ceiling is a live risk even if 60 is admitted. To avoid spending the long boards on a test that its own rule would void: the four short boards, the agents alone and the two long agents run first. If all four short boards are within 0.01 of the record, the void rule is already met (four of eight boards) and the long boards are not run. Otherwise the long boards run and everything is read as written above. Nothing else changes.
