# Where does a leaderboard lose on a problem that needs passing on? Staircase

Written 2026-11-26 at 16:54, before any session of this test. Nothing below may change after its first session; anything learned later goes in a dated note at the end.

## Why this, and what Bogdan asked of it

Three real problems in a row left little after one agent's session (`plans/candidates.md`, `plans/sequences.md`, `plans/predict.md`), because the method for each is textbook knowledge the agents already hold. A problem is bigger than one agent only when what must be learned is not known in advance and each agent can gather only a little of the evidence. Staircase is built that way and grokking has that shape naturally. Bogdan left the choice to me with one condition: Staircase is synthetic, so it has to give either a result or an explanation we can use afterwards. Staircase is the workbench; grokking is where the result has to hold.

## What we already have on Staircase

A hidden machine of six stages; a stage can be measured only once a program predicts the stage before it well; each agent gets 20 measurements. On 2026-11-25, one colony each, on the machine of seed 11: twelve agents alone scored 15, a leaderboard of twelve 61, one agent holding all 240 measurements 96.

Read again today, that leaderboard's record shows where it lost. In its second and third rounds all four agents fired their whole allowance at the newly opened stage within the first 18 to 44 seconds of the round, before any of them could see the others' results: 80 measurements on a stage for which the single agent used 36. Nobody had a measurement left for the next stage, so the colony cleared one stage per round and never reached stages five and six.

So the hypothesis is specific: the leaderboard's loss on this kind of problem comes from agents who arrive together doing the same thing, not from what the record holds.

## Arrangements

All on the machine of seed 11, `claude-sonnet-5-5`, twelve sessions of 20 measurements and 15 submissions each, the same shared record (every program and every measurement visible to all) and the same text for every agent unless stated.

| Arrangement | What differs | Colonies |
|---|---|---|
| **Four at a time** (`open_board`) | the standard leaderboard: three rounds of four | 4 |
| **Two at a time** (`open_board_pairs`) | the same leaderboard in six rounds of two | 4 |
| **Relay** (`relay`) | three rounds of four, but in each round the last two agents are told that the first two are working on the next step, and to wait for a better program to appear before they start, then build on it; they get one extra command, `wait` | 4 |
| **One agent holding everything** (`solo_long`) | a single agent with all twelve sessions' allowance | 2, beside the one from 2026-11-25 |

146 sessions. The score of a colony is the benchmark's delivered score: the true score, from 0 to 100, of the program the colony ends up choosing.

## Readings, fixed now

Two arrangements are compared colony against colony: 16 comparisons, the higher score wins.

- **Arriving together costs** if two-at-a-time wins at least 13 of the 16 against four-at-a-time and loses at most 2.
- **Assignment recovers it** if relay wins at least 13 of the 16 against four-at-a-time and loses at most 2.

And three sizes, from the medians:
- **What arriving together costs:** two-at-a-time minus four-at-a-time.
- **What passing knowledge through the record costs:** one agent holding everything minus two-at-a-time.
- **How much of the first loss assignment recovers without doubling the rounds:** (relay minus four-at-a-time) as a share of (two-at-a-time minus four-at-a-time).

## The explanation each outcome gives

- **Two-at-a-time far above four-at-a-time.** The leaderboard's record was fine; its loss was simultaneous agents duplicating one another. For grokking, where every experiment is a training run, the first thing to build is something that makes agents who arrive together run different experiments.
- **Two-at-a-time about equal to four-at-a-time.** Duplication is not the loss. Then each arrival needs its own measurements whatever the record holds, and the record's content is what to work on.
- **Relay about equal to two-at-a-time.** Telling agents who does what recovers the loss without slowing the colony down, which is what matters with many agents at once. **Relay about equal to four-at-a-time:** the agents did not follow the assignment or the waiting failed, and the record will show which.

Alongside, as description: measurements per stage in each round, stages cleared per round, and measurements spent on a stage that already had a passing model.

## Order of running

Four-at-a-time, two-at-a-time and the two single agents start now. Relay needs a small addition to the lab (the `wait` command) and runs after it is built and checked with stand-in agents. I will have seen the other arrangements' results by then; the rules above are fixed before any of it.

## Predictions

- Four at a time: median 55 to 65, clearing four stages.
- Two at a time: median 78 to 90.
- Relay: median 70 to 88. I put it at three chances in five that it clearly beats four-at-a-time; the risk is that the waiting agents do not wait.
- One agent holding everything: 93 to 97.
- So arriving together costs 20 to 30 points and passing knowledge on costs 5 to 15.

## Size

146 sessions, about $50 on the meter and under an hour of running.

## Note, 2026-11-26 17:31: the first part, and one change to relay before any relay session

**The first part ran 16:54 to 17:25** (98 sessions, $25.36): the four colonies of four-at-a-time, the four of two-at-a-time and the two single agents.

| Arrangement | Delivered, colony by colony | Median | Predicted |
|---|---|---|---|
| Four at a time | 46.1, 59.6, 72.2, 76.4 | 65.9 | 55 to 65 |
| Two at a time | 78.5, 85.4, 88.1, 89.8 | 86.8 | 78 to 90 |
| One agent holding everything | 92.2, 92.5 (and 95.8 from 2026-11-25) | 92.5 | 93 to 97 |

- **Arriving together costs: yes, by the rule.** Two-at-a-time won all 16 comparisons against four-at-a-time (13 were needed, at most 2 losses).
- What arriving together costs: 86.8 - 65.9 = **20.8 points** (predicted 20 to 30).
- What passing knowledge through the record costs: 92.5 - 86.8 = **5.8 points** (predicted 5 to 15).

As description. Four-at-a-time spent a whole round's 80 measurements on one or two stages and had three, four, four and five stages with a passing model at the end. Two-at-a-time spent each round's 40 measurements on one stage from the third round on and had five, six, six and six. The single agents used 26 to 56 measurements a stage. So a pair still uses about as many measurements on a stage as one mind does; the waste is in the third and fourth agent of a round of four.

Programs cut off by the 20 CPU-second limit: three late programs in one four-at-a-time colony (`four3`, 16:59), one in `two4` (17:06), four in the single agent `solo2` (from 17:08). None was the program a colony delivered. The machine was not idle during this part: besides the ten colonies, I ran a two-minute timing benchmark (about 17:01 to 17:04) and, from 17:11, a scan of grokking runs on six cores. No cut-off in a leaderboard colony falls inside either, and `solo2`'s began before the scan, so I see no sign that this load changed a result.

**Relay, as built (the `wait` command and `organizations/relay.py`; 172 tests pass).** In each round the first two agents get the leaderboard's text unchanged. The last two also get the `wait` command and this paragraph, exactly:

> YOUR JOB: two other researchers who started at the same moment as you are working on the next step now, so do not start on it yourself. First run `python3 lab.py wait`: it returns when a program better than the best one there was when you started appears on the board, or after 90 seconds (then run it again). When it reports a better program, fetch that program and work on what comes after it. Do not use your experiments or your submissions before that. If three waits in a row report nothing, start from the best program on the board yourself.

**One change, made after the rehearsal with stand-in agents and before any real relay session.** As first built, a waiting agent in the first round was released by any program at all, and the first thing a first agent submits is often the unchanged starting program, to see its score (0). The waiting pair would then have been told that a better program had appeared one second into the round. Now a program releases a waiting agent only if its practice score is above both the best there was when the agent's session started and the starting point (0). With stand-in agents that wait as told, the colony then put each round's measurements on two successive stages (30, 40, 10 on stages 1 to 3; then 30, 45, 5 on stages 3 to 5; then 30, 50 on stages 5 and 6). That shows the mechanism works, not what real agents will do.

Left as built, on purpose: any gain, however small, releases a waiting agent, so the program it is told about may not yet open the next stage; and a second `wait` then answers at once. Whether real agents then improve that program from the shared measurements or measure the same stage again is part of what this arrangement tests.

I have seen the table above before running relay, as this plan said I would. The reading for relay is unchanged: it wins at least 13 of the 16 against four-at-a-time and loses at most 2.

## Note, 2026-11-26 17:40: the result

Relay ran 17:31 to 17:39 (48 sessions). The whole test: 146 sessions, $35.27, as sized.

| Arrangement | Delivered, colony by colony | Median | Predicted | Minutes a colony took |
|---|---|---|---|---|
| Four at a time | 46.1, 59.6, 72.2, 76.4 | 65.9 | 55 to 65 | 5 to 9 |
| Relay | 69.5, 76.4, 80.2, 80.2 | 78.3 | 70 to 88 | 5 to 8 |
| Two at a time | 78.5, 85.4, 88.1, 89.8 | 86.8 | 78 to 90 | 7 to 19 |
| One agent holding everything | 92.2, 92.5 (and 95.8 from 2026-11-25) | 92.5 | 93 to 97 | |

**Readings, by the rules fixed at 16:54.**
- **Arriving together costs: yes.** Two-at-a-time won 16 of 16 against four-at-a-time.
- **Assignment recovers it: yes, exactly at the bar.** Relay won 13 of the 16 against four-at-a-time, lost 2 and tied 1 (13 wins and at most 2 losses were needed). One win fewer and it would read "not shown".
- What arriving together costs: 86.8 - 65.9 = **20.8 points**.
- What passing knowledge through the record costs: 92.5 - 86.8 = **5.8 points**.
- Share of the first loss that assignment recovers without doubling the rounds: (78.3 - 65.9) / (86.8 - 65.9) = **59 percent**.

Every prediction held except two that missed by a point: four-at-a-time's median (65.9 against 55 to 65) and the single agents (92.2 and 92.5 against 93 to 97).

**What the relay colonies did.** All 24 waiting agents ran `wait` first and were released after 19 to 51 seconds. From the second round on it worked as meant in all four colonies: the first pair put its 40 measurements on one stage and the waiting pair its 40 on the next (stages 2 and 3, then 4 and 5), so every relay colony had five stages with a passing model at the end, where four-at-a-time had three, four, four and five. In the first round it did not work: the program that released the waiting pair was a first rough fit of stage 1 (its score on stage 1 was 57 to 78, and a stage opens the next one at 80), so stage 2 was still closed to them and they spent their 40 measurements on stage 1 as well (64 to 72 measurements on stage 1 in all). That one lost round is why no relay colony reached stage 6, which three of the four two-at-a-time colonies did. The cause is the release rule I left as built ("any gain releases a waiting agent"): the signal should have been "the next step is open", not "something better exists".

Two relay sessions ended without a hand-over (one permission refusal each, the known flaw; two-at-a-time had two as well). No relay program was cut off by the CPU limit.

**The explanation this gives, for use on a real problem.**
1. On a problem where each agent can gather only a little evidence and results build on one another, a shared record already carries nearly everything: handing knowledge on through it cost about 6 points of 100 against one mind holding all of it.
2. The leaderboard's loss is elsewhere: agents who arrive together read the same record, draw the same conclusion and spend their evidence on the same thing. That cost about 21 points, three and a half times as much.
3. The loss is recovered by deciding who does what among those who arrive together, without changing what the record holds and without slowing the colony down. A crude rule (half of each round waits for the other half's result) recovered 59 percent in the same running time as the plain leaderboard; done in strict turns (two at a time) it is fully recovered at about twice the time.
4. The rule failed exactly where its signal was wrong. What an agent should wait for, or be sent to, has to be stated in terms of the work ("this step is done"), not in terms of the score ("something scored higher").

Limits: one synthetic problem, one machine (seed 11), four colonies an arrangement, and a relay result that sits on the bar. Not tested here: more than four agents arriving at once, where the same loss should be larger.
