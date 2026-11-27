# The replicate test of the leaderboard, on the Workshop

Written 2026-11-26 at 01:23, one minute before the first session of this test started. Nothing below may change after the first session starts; anything learned later goes in a dated note at the end.

## Question

When a leaderboard colony stops improving, is that the limit of the problem, what a leaderboard always does on that problem, or an accident of what its first agents happened to find?

So far every arrangement ran once per workshop, so these cannot be told apart. In the prototype, on one workshop of four (now `world1`), a plain board ended at 52 to 53 while three other arrangements ended at 59 to 61. That is a hint and nothing more.

## Design

Task, brief, scoring and agents exactly as in the reference checkpoint: `orgbench` Workshop, `claude-sonnet-5-5`, 12 sessions per colony. "Board" below is the `open_board` organization: twelve agents in three rounds of four, everyone sees every program and score and may take the best. It is a leaderboard with notes.

| Workshop | Why | Colonies |
|---|---|---|
| `world1` | the one where the prototype hinted at a break | six identical boards; one colony of twelve agents alone (`independent`); one agent with all twelve sessions (`solo_long`) |
| `world0` | control: in the prototype nothing beat the board | five more boards; the board, the twelve alone and the single agent from the reference checkpoint of 2026-11-25 (same code and brief) serve as the sixth board and the yardsticks |

145 sessions. Three board colonies run at a time.

## Measures

- **Delivered score (primary).** The score on the 144 unseen episodes of the program the colony hands over by its own rule (the highest claim). Nothing is selected on the unseen episodes, so it is not flattered by luck.
- **Best produced (secondary).** The best unseen-episode score of any program in the colony's record. Optimistic, because it is a maximum over many noisy scores.
- **Is a difference real?** Two programs are compared on the same 144 unseen episodes by resampling episodes (2,000 resamples). A difference is real if its 90% interval excludes zero.
- **Validity.** No session errors and no idle sessions. Every delivered program is scored again on an idle machine; if it moves by more than 1.5 points the program is sensitive to timing, it is flagged, and the idle-machine value is used.

## Verdicts, fixed now

For one workshop, let the six boards' delivered scores have range R (highest minus lowest).

- **LOCK-IN.** R is at least 8, and the difference between the highest and the lowest board is real. Identical colonies end in different places.
- **RELIABLE STALL.** Not lock-in, and a yardstick (the twelve alone, or the single agent) delivers at least 5 points more than at least four of the six boards, each difference real. Boards agree with each other and something else does better.
- **GHOST.** Neither. Boards agree and nothing does better.

The thresholds are not tuned to anything in this test: 8 is the lower end of the 7 to 9 gap in the prototype, and 5 is the "apart" bar of the reference plan.

**PASS (the leaderboard breaks on the Workshop):** lock-in or reliable stall on `world1`. **FAIL:** ghost on `world1`. The control is read by the same rule and qualifies the verdict: a break on `world0` too means it is not special to the workshop we picked; a ghost on both means the Workshop cannot show a break.

## Also reported, without a verdict

- How many agents working alone a board is worth: the expected delivered score of k of the twelve alone (their pick by highest claim), for k from 1 to 12, against the boards' median. Rough, because the pool is twelve.
- Per board: the round in which its delivered program appeared, the kinds of approach in its last round, programs tried per agent.

## Predictions

- `world1`: R between 6 and 12; lock-in with probability about one half. The single agent delivers at least the boards' median.
- `world0`: R smaller than on `world1`; ghost or reliable stall.
- No board of twelve is worth more than twelve agents alone.

## What this result decides

Two candidate problems are prepared in parallel (see `plans/candidates.md`). Which one is run next follows this rule, written before the result:

1. **Lock-in on `world1`:** the deterministic construction problem (exact score, no noise), to see whether lock-in appears without noise.
2. **No lock-in, but a luck signature** (in at least three of the six `world1` boards the delivered program scores at least 5 points lower on the unseen episodes than on the practice episodes): the noisy heuristic-design problem with a published best, where the choice of what to trust is the lever.
3. **Otherwise:** the deterministic construction problem, as the strongest attempt to make a leaderboard break. If it does not break there either, that is a real negative.

## Note added 2026-11-26 at 02:17: verdict for `world1`

All 85 sessions ran without errors, time-outs or idle sessions. Every delivered program scored exactly the same when run again on an idle machine, so nothing here is a timing effect.

| Colony | Delivered | Best produced |
|---|---|---|
| Board 1 | 51.8 | 54.4 |
| Board 2 | 34.5 | 35.5 |
| Board 3 | 36.9 | 38.7 |
| Board 4 | 26.3 | 29.8 |
| Board 5 | 69.7 | 69.7 |
| Board 6 | 51.1 | 58.2 |
| Twelve alone | 30.7 | 35.2 |
| One long agent | 67.5 | 68.4 |

- Range across the six boards: 43.4. Highest minus lowest: +43.4, 90% interval +39.6 to +47.3, so the difference is real. **Verdict: LOCK-IN. The test passes: the leaderboard breaks on the Workshop.**
- The single long agent is 5 or more above five of the six boards, each difference real. The twelve alone are above none.
- Luck signature present (four of six boards delivered a program scoring 5 or more lower on the unseen episodes than on practice), but branch 1 of the rule comes first.
- No number of the twelve alone matches the boards' median (44.0): their expected delivered score levels off at 31.

Against my predictions: I guessed a range of 6 to 12. It is 43. The single agent did beat the boards' median, as predicted. "No board of twelve is worth more than twelve agents alone" was wrong here: every board but one beat the twelve alone.

By the rule, the next problem is **spread points**. The control workshop (`world0`) is run after the spread-points test, so that the test Bogdan asked for is finished first; the design of the control is unchanged.

## Note added 2026-11-26 at 02:48, before any session on `world0` or `world3`: a third workshop

The candidate problem failed its admission pilots (see `plans/candidates.md`), so by the fallback declared there the remaining budget goes to the Workshop. Added to this test, with the same design, measures and verdict rule as above:

| Workshop | Why | Colonies |
|---|---|---|
| `world3` | a third workshop; in the prototype its board moved once the brief was fixed | six identical boards; twelve agents alone; one agent with all twelve sessions |

85 more sessions, 230 in all. The control `world0` runs as designed.

Predictions, written after seeing `world1` and before these runs. My original prediction for `world0` (a smaller range than `world1`, ghost or reliable stall) stays on record; having seen a range of 43 on `world1`, I now think lock-in on both `world0` and `world3` is more likely than not, with ranges smaller than 43. If `world0` shows a ghost, the break is specific to some workshops, which is what the research said to expect.

## Note added 2026-11-26 at 04:29: verdicts for `world0` and `world3`, and three sessions that ended early

All 145 sessions ended without errors or time-outs, and every delivered program scored within 1.5 points when run again on an idle machine (the largest move was 1.3), so the recorded scores are used.

**Three sessions ended early without handing over**, all in the same way: the agent started a run in the background and ended its turn to wait for it (its last message says so), and a session of this kind ends when the agent ends its turn. The script's validity line does not catch this, because it looks for errors, time-outs and sessions with no activity; I found them by reading how every session ended. They are:

- the single long agent on `world3`: it stopped after 15 minutes, 24 of its 180 allowed programs and $1 of its $36. It handed nothing over, so by the colony's rule it **delivered nothing**. Its best program up to then scored 49.9 on the unseen episodes. This run is **void** as a yardstick;
- one agent in the first round of board 1 on `world3`, after 9 programs;
- one agent in the last round of board 2 on `world0`, before any program of its own was scored.

None of the 85 sessions on `world1` ended this way.

### `world0`, the control

| Colony | Delivered | Best produced |
|---|---|---|
| Board 1 (from the reference checkpoint) | 41.8 | 43.0 |
| Board 2 | 41.5 | 41.5 |
| Board 3 | 45.6 | 47.4 |
| Board 4 | 41.8 | 45.0 |
| Board 5 | 47.2 | 48.3 |
| Board 6 | 50.7 | 50.8 |
| Twelve alone (from the reference checkpoint) | 45.3 | 47.1 |
| One long agent (from the reference checkpoint) | 48.2 | 48.6 |

- Range across the six boards: 9.2. Highest minus lowest: +9.2, 90% interval +7.0 to +11.3, so the difference is real. **Verdict: LOCK-IN**, by a small margin over the bar of 8.
- Without board 2 (the board that lost an agent to an early ending) the range is 8.9 and the difference between the highest and the lowest board is still real, so the verdict does not hang on that board.
- The long agent is 5 or more above three of the six boards; the bar for a reliable stall is four. The twelve alone are above none.
- No luck signature: two of six boards, and the bar is three.
- The boards' median (43.7) is matched by ten of the twelve agents alone.

### `world3`

| Colony | Delivered | Best produced |
|---|---|---|
| Board 1 | 48.0 | 50.0 |
| Board 2 | 50.8 | 51.5 |
| Board 3 | 47.6 | 53.2 |
| Board 4 | 59.4 | 59.4 |
| Board 5 | 40.5 | 42.6 |
| Board 6 | 49.2 | 55.9 |
| Twelve alone | 42.6 | 46.4 |
| One long agent | void: delivered nothing | 49.9 before it stopped |

- Range across the six boards: 18.9. Highest minus lowest: +18.9, 90% interval +16.3 to +21.8, so the difference is real. **Verdict: LOCK-IN.** The verdict is read from the boards alone, so the void long agent does not enter it. Without board 1 (the board that lost an agent) the range and the verdict are the same.
- The twelve alone are 5 or more above none of the boards. No number of them matches the boards' median (48.6): their expected delivered score reaches 43 with all twelve.
- No luck signature: none of six boards.

### All three workshops

| Workshop | What the six boards delivered | Range | Verdict |
|---|---|---|---|
| `world1` | 26.3, 34.5, 36.9, 51.1, 51.8, 69.7 | 43.4 | lock-in |
| `world0` | 41.5, 41.8, 41.8, 45.6, 47.2, 50.7 | 9.2 | lock-in |
| `world3` | 40.5, 47.6, 48.0, 49.2, 50.8, 59.4 | 18.9 | lock-in |

The test passed on `world1`. The control and the third workshop show that it is not special to that workshop. The size differs a great deal between workshops, and on the control it is only just over the bar.

Against my predictions. The original one for `world0` was half right: the range is smaller than on `world1`, but the verdict is lock-in and I had said ghost or reliable stall. The one written at 02:48 (lock-in on both, with ranges under 43) was right on both. "No board of twelve is worth more than twelve agents alone" is wrong again: on `world0` three boards delivered more than the twelve alone and three less, and on `world3` five of six delivered more.

### One rerun, declared before it starts

The design calls for one agent with all twelve sessions on `world3`. The session that ran is void for the way it ended, not for its score. It is rerun **once**, with the identical brief, limits and model, into `w3-solo2`. Both sessions are reported. The verdict for `world3` is fixed above and the rerun cannot change it; it fills in the yardstick and nothing else. If the rerun also ends early without a hand-over, the yardstick is reported as missing and there is no third attempt. The brief is not changed tonight to prevent early endings, because that would make this long agent differ from the two it is compared with; the repair to how sessions are run is listed for later.

## Note added 2026-11-26 at 04:54: the rerun of the long agent on `world3`, and each board against the yardsticks

The rerun (`w3-solo2`) ran as designed: 63 programs in 21 minutes, $2.60, and it handed over. It delivered **46.0** (the same when scored again on an idle machine); its best program scored 49.1. The void first session is kept in `w3-solo`.

On `world3` the long agent is 5 or more above one of the six boards (the bar for a reliable stall is four). Five of the six boards delivered more than it did. The verdict for `world3` is unchanged, as declared.

Each board against the two yardsticks, on the same 144 unseen episodes (a difference counts when its 90% interval excludes zero). This table is description; no verdict was attached to it beforehand.

| Workshop | Boards really above the long agent | Really below it | Boards really above the twelve alone | Really below them |
|---|---|---|---|---|
| `world1` (long agent 67.5, twelve alone 30.7) | 0 of 6 | 5 of 6 | 5 of 6 | 1 of 6 |
| `world0` (long agent 48.2, twelve alone 45.3) | 1 of 6 | 4 of 6 | 1 of 6 | 3 of 6 |
| `world3` (long agent 46.0, twelve alone 42.6) | 3 of 6 | 1 of 6 | 5 of 6 | 0 of 6 |

A limit to keep in view: each board was run six times per workshop, but the long agent only once. Boards vary by 9 to 43 points between identical runs, and nothing here says how much a long agent varies.

Also description, read from the records of all eighteen boards: the 72 first-round agents ran 12.8 programs each on average, of 15 allowed; the 144 agents of rounds two and three ran 3.4. Of the 93 later agents who ran three programs or fewer, none beat their board's earlier best by 5 points or more on the unseen episodes; of the 11 who ran eight or more, six did. All seven jumps of 5 points or more came from later agents who ran between 6 and 14 programs. Which way the cause runs is not settled by this: agents may keep working because their first tries succeed.

Totals for the replicate test tonight: 231 sessions, $56.49 on the meter, 1,804 programs.

## Note added 2026-11-26 at 10:07: why the boards fell short, read from the records (no new sessions)

The question asked: do the boards fall short on the Workshop for reasons a real challenge would also have? This note is description only. No rule was set for it beforehand, no session was run for it, and no verdict above changes. Scripts and outputs: `analysis/readings/why_read.py`, `why_read2.py`, `why.txt`, `why2.txt`, `why_summary.json`. "Later agent" means one of the eight who arrive on a board after its first four (144 in all, 495 programs). "The top" means the highest practice score on the board when the agent arrived. Closeness of two programs is the share of their text they have in common (1 = same text).

**The scoring is not what makes boards differ.** The practice score (24 episodes) differs from the score on the 144 unseen episodes by 4 to 6 points from program to program (standard deviation 5.7, 3.7, 5.7 on `world1`, `world0`, `world3`). The same program submitted twice gave the same practice score in most cases (median gap 0; 4% to 14% of rerun programs moved by 2 or more), so this is the small practice set, not timing. The rule that picks the delivered program cost a median 1.8 points against the board's true best program (largest 7.1). The spread between identical boards is nearly as large on their true best programs (39.9, 9.3, 16.8) as on what they delivered (43.4, 9.2, 18.9). Of the 495 later programs, 27 (5%) were really better than the leader by 2 or more on unseen episodes without showing above the top on practice.

**Later agents work next to the leader, and little.** Agents alone, whose brief differs from the board brief only in the paragraph about seeing others' work, ran 12.7 to 13.1 programs each of 15; later agents on a board ran 3.4. Of their programs, 45% were near copies of the top program (closeness 0.9 or more), 36% edits (0.6 to 0.9), 13% rewrites, 6% different programs. 132 of 144 fetched the top program. 22 of 144 wrote at least one program with closeness under 0.6; their first such program scored a median 13.4 below the top (16 of 22 below it). Of those 22, the 16 who gave it five programs or fewer produced one real gain of 2 or more; the 6 who gave it six or more produced five (two of them of 5 or more). The 114 who stayed near the leader throughout produced 13 real gains of 2 or more, five of them of 5 or more. Four of the seven gains of 5 or more came after the agent had run two to eight programs without a real gain. 51 later agents had a program 10 or more below the top; 26 of them ran at most one more program afterwards.

**They stop whether or not they beat the top.** After a program below the top a later agent stopped 30% of the time; after one above it, 22%. The account in the morning message ("fail to beat it in two or three tries, and stop") was too simple. By keyword counts over the closing messages (rough): 95 of 144 mention noise, 43 a plateau, and 106 name ideas they did not try; 97 of those 106 left eight or more of their 15 submissions unused.

**Total work is about the same as one long agent chooses to do.** Boards ran 60 to 103 programs each (means 80, 73, 83 by workshop); the long agent ran 77, 100 and 63 of its 180.

**What in this is the lab's own doing.** The brief permits early stopping ("When your submissions are used up, or earlier if you choose") and asks for small steps ("Work in small steps: one idea per submission"); agents alone get the same two lines and still use 13 of 15, so the sight of a filled board is what changes behaviour, but whether one added sentence (use every submission) would remove the early stopping is **not tested**. The 24 practice episodes were a choice. The Workshop fits inside one agent's session, which a real open problem does not. Twelve agents with fifteen tries of a few seconds each is far smaller than a real challenge.
