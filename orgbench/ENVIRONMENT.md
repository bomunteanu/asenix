# The environment, version 1: a library of lines

Written 2026-11-26 after the leaderboard broke on the sequences problem (`plans/sequences.md`), and approved for building by Bogdan the same day. It is built (`organizations/lines.py`); its test is `plans/environment1.md`. Several things changed between approval and the main test, the largest being walls between lines after the first pilot; they are listed at the end.

## The problem it has to solve

On the sequences problem a leaderboard of 24 agents was worth four agents working alone. The leaderboard did not send agents the wrong way. It convinced them there was nothing left to do: 42 of the 48 agents in rounds four to six ran no program, after reading notes that reported failed searches as a verdict. Agents who kept searching found a better sequence three separate times.

Three facts about these agents, from about a thousand sessions, shape the design:

- **They do what their reading material says counts, and no more.** Changing one line of the instructions once raised later agents' work from 0.4 to 6 programs each.
- **They take the best thing they are shown.** So variety cannot come from the agents; it has to come from what the environment shows and asks.
- **They have no careers.** In human science, credit pushes some people onto unpopular lines when the main one is crowded. Nothing we offer an agent outlives its session, so the environment has to do that allocation itself.

That is what "an incentive apart from score" has to mean here: a job that only this agent has, and a record that counts the job's product, not only a top score.

## The idea in one picture

In ant terms, a leaderboard is a colony where every ant follows the strongest trail and no trail ever fades. Version 1 gives each trail a strength that comes from recent finds, lets it fade when nothing is found, always sends some ants off the trails, and sends more when the main trail goes cold.

## Four rules

| Rule | What the environment does | Where it comes from | What we saw that it answers |
|---|---|---|---|
| **1. Lines, not a ranking** | Every program belongs to a line: one way of attacking the problem. The record is kept and shown by line. Every attempt of a line is listed, the failed ones too. | Lakatos: the unit to judge is the research programme, not the single result. Popper: a library keeps problems and failures, a scoreboard keeps one answer. | The leaderboard showed the top eight programs and the last eight notes. Failures were visible only as someone's summary of them. |
| **2. One line and one job per agent** | Each arriving agent is given a line and a job, and stays on it for the whole session. The jobs: found a line, develop a line, test a stalled line, scout a new line. | Lakatos and Feyerabend: sticking with a line for a while is rational. Kitcher and Strevens: careers divide labour in human science. | Later agents on a leaderboard had no job that survived "the leader looks unbeatable", so they handed it over in seconds. |
| **3. Effort follows trajectory, young lines are protected, and a stall triggers a search** | Agents are sent where recent attempts have paid most, not where the score is highest. A new line gets its second agent before anything else. There is always one scout per round, and a second one after a round that did not improve the group's best, unless a new line is waiting for that place. One agent always stays on the leading line. | Laudan: accept the line with the best record, pursue the one improving fastest. Lakatos: treat budding programmes leniently. Kuhn: a crisis is when the leading approach stops solving its puzzles; a new approach starts out worse. | A fresh leaderboard beat a continued one four times out of four. On the Workshop, agents told to scout found a better approach in two of four workshops. |
| **4. Odds, not verdicts** | The environment computes each line's track record itself (programs tried, how many improved it, the gap since the last improvement) and shows those counts above anyone's notes. A stalled line is described as "40 programs without an improvement", never as finished. The agent sent to a stalled line is told to try what the notes did not. | Popper: a track record is a report of tests survived, not a proof; progress comes from serious attempts to refute. | "About 70 random-start searches ... more random seeds are unlikely to pay off", when roughly one program in three hundred did find better. |

## What an agent sees

`board` opens with a page the environment computes from the record (the numbers in this example are made up):

```
LINES
 line  idea, in its founder's words                 best   programs  improved in last 10  since last improvement
 A     tabu search among symmetric sequences        86.5   41        1                    17 programs
 B     start from number-theoretic sequences        71.2   12        4                    2 programs   (new: first in turn for another researcher)
 C     annealing with restarts                      78.8   26        0                    26 programs
 D     ...
The group's best has improved 6 times. The longest wait between two improvements was 38 programs.
So far: 5 lines opened, 3 stalls tested, 1 of them broken.
```

Below it: every program of the agent's own line with its score and one-line note, then that line's hand-over notes. An agent can fetch only its own line's programs.

## What an agent is told

The task description, the tool text, the goal sentence and the hand-over text stay exactly as they are now. The environment replaces the leaderboard's one paragraph with this, for every agent:

> Other researchers are working on the same problem, and the group's work is kept by line. A line is one way of attacking the problem, worked on by one researcher at a time. `board` shows every line: its idea in its founder's words, its best score, how many programs it has tried and how many of its recent programs improved it. It also lists every program of your own line, including the ones that failed, and your line's hand-over notes. `fetch ID` saves a program of your own line into your folder. Other lines' programs cannot be fetched: each line has to show what its own idea can do.
>
> The counts on the board are facts. The notes are opinions. A line that has gone many programs without improving has not been shown to be finished: the board reports how long this group has waited between improvements before.
>
> You are given one line and one job for this session, below. The group's best program in the end depends on its lines: a line that overtakes the leader adds to it, and so does a fair test showing that a line has stopped paying. Stay on your line for the whole session and use your submissions on it.

Then one of four jobs:

- **Founder** (the first four agents, who do not see each other's work): "YOUR JOB: found a line. Nothing has been tried yet. The other researchers starting now are each founding a line of their own; you do not see their work and they do not see yours. Choose one way of attacking the problem and develop it through your submissions. Begin your hand-over note with the line's idea in one sentence, then what you tried and what happened, with numbers."
- **Developer**: "YOUR LINE: {line}. YOUR JOB: develop it. It improved in {k} of its last {m} programs. (For a line with one program: "It has one program so far.") Start from its best program and its notes and push it further. In your hand-over note say what you tried and what happened, with numbers."
- **Tester**: "YOUR LINE: {line}. YOUR JOB: test whether it has really stopped improving. It has gone {g} programs without an improvement, and its notes give reasons. Treat those reasons as claims to be tested, not as facts. Work out what the earlier programs did not try (larger changes, other settings, another way of using the same idea) and try that. If you improve the line, the claim is refuted. If you do not, record exactly what you tried and how many times, so the next reader can judge the odds."
- **Scout**: "YOUR LINE: {letter}, which you are opening. YOUR JOB: open a new line. The board lists the lines that exist. Find a way of attacking the problem that differs in kind from all of them, not a variation of one, and prefer a bold idea to a safe one. A new line is first in turn for another researcher whatever it scores, so it is not measured against the leader yet: it is measured by whether it works and is still improving when you hand it over. Begin your hand-over note with the line's idea in one sentence."

## How agents are allocated

Fixed rules, computed from the record, the same on every problem.

- **Round one:** four founders, each on its own line, unable to see one another. Four independent starts, because agents alone were the best arrangement on this problem and because agents who see each other copy.
- **Every later round of four:**
  - one agent on the line that holds the group's best program;
  - one scout, always;
  - the other two places go first to new lines, oldest first, so that a new line gets its second agent before anything else;
  - a place still free after that goes to a second scout if the round just finished did not improve the group's best, and otherwise to the older line whose last ten programs improved it most.
- **Developer or tester:** an agent sent to a new line develops it. An agent sent to an older line tests it if its last session brought no improvement and it has gone at least one program without one; otherwise it develops it.
- **One agent per line per round**, so two agents never duplicate each other on the same line at the same moment.
- **The final answer** is chosen as now.

## What stays fixed

The problem, the model, the tools, the budget of fifteen submissions per agent, the goal sentence and the hand-over text. The environment uses only what the approved rules already leave free: schedule, visibility, assignment, the record and selection (`SPEC.md`, section 3). It contains no logic written for one problem.

It needs three additions to the benchmark's code and none to its rules: a page the organization computes for `board`; assignment decided at the start of each round from the record (today the whole schedule is fixed before the first session); and a board that lists all of a line's programs.

## Choices I made that you may want to reverse

- **Walls between lines (reversed after the first pilot).** The proposal chose an open library, in which agents could read every line's programs, and named walls as the first thing to try if lines collapsed into copies of the leader. In the first pilot they did: every line ended up returning the leader's sequence. So an agent can now fetch only its own line's programs. What still travels between lines is each line's idea in one sentence and its counts.
- **A quarter of each round scouts, half after a stall when no new line is waiting.** Our Workshop run used about a third and found better approaches in two of four workshops. On the dial puzzle scouting was slightly worse.
- **Notes stay, under the counts.** Agents' prose carries real knowledge and also carried the false verdict. I kept it and put the environment's own counts above it.
- **No stated predictions, no decay clock, no hidden leader.** The research lists these too. I left them out so that version 1 has four rules, not eight.

## What would count against it

The research is blunt about designs like this one: so far, simple levers (agents alone, fresh starts, one sentence of instruction) have beaten structure, and one scaffold with a "Kuhn agent" lost to plain sampling at seven to eight times the cost. So the test has to include the simple levers:

- **Agents alone**, the yardstick for your measure, with a larger pool than 24 so that worth can be read above 24.
- **The leaderboard at its best:** the plain leaderboard with every sentence above that does not depend on lines ("The counts are facts, the notes are opinions ... use your submissions"). If that alone repairs the leaderboard, the structure adds nothing on this problem.

The environment is then read in steps, on your measure: does it beat the leaderboard at its best; is it worth more than its own number of agents alone; does its worth per agent rise from 12 to 24 agents. The pass and fail rules for each step are written before any run, as a separate plan.

If it wins, the follow-up is to remove one rule at a time and see which one carried it.

## Size

Building: a new organization of about 200 lines, the three additions and their tests. Testing on the sequences problem at length 109: four colonies of 24 for the environment, four for the leaderboard at its best, and 24 more agents alone. About 220 sessions, roughly $100 on the meter and two hours, if agents use their submissions as intended.

## Changed between approval and the first run

All three were made on 2026-11-26 before any agent had seen the environment, after a rehearsal with stand-in agents.

- **A new line's second agent now comes before a second scout.** As approved, the rules could not all hold at once: after a stall, two new lines were opened per round while only one place was left to follow new lines up, so in a long stall half of the new lines were never looked at again. Now the two places after the leader's agent and the scout go to waiting new lines first, and a second scout is sent after a stall only if a place is still free. In a colony of 24 that never improves after its first round this opens 11 lines instead of 13, and every line opened before the last round gets its second agent.
- **"Guaranteed" became "first in turn".** A line opened in a colony's last round gets no second agent, so the promise to scouts was not strictly true.
- **The board lists every run of a program in a line**, where the leaderboard lists identical programs once. A program that searches at random gives a different sequence each time it is run, so each run is an attempt.

Smaller: the founders are told that they cannot see one another, and the counts in the job texts are written so that they read correctly for one program.

### After the first pilot (12 agents, 12:23 to 12:41)

- **Walls between lines.** With the open library, every later agent on every line first copied or re-ran a program that returns the leader's sequence, then searched from it or kept it as a fallback. All six lines ended at the same sequence, 30 of the 55 programs the later agents ran had no result of their own, and a line's record no longer said what its idea could do. An agent can now fetch and hand over only its own line's programs. Three sentences that offered borrowing from other lines were removed from the texts above.
- **A line's idea is shown up to 160 characters**, not 90, because the founders' first sentences were cut off before they named the method.

# The environment, version 2: the library, with a part of the map for each agent

Written 2026-11-27 after the leaderboard broke on the grokking map (`plans/grokking.md`, note of 01:30) and approved for building by Bogdan the same morning ("Yes, build it"). Code: `organizations/library.py`, with the division of the map in `tasks/grokking/parts.py`. Its design, rule and predictions were fixed before any code in the plan's note of 10:00.

## The problem it has to solve

On the grokking map three leaderboards of twelve delivered 13, 14 and 14, where one agent holding the same 96 training runs delivered 40 and 55. The records show two losses.

- **Where the runs were put (about 10 points).** Every agent holding 8 runs changed one setting at a time around the standard setting named in the brief. In a leaderboard's first round 53 to 81 percent of runs repeated another agent's.
- **Choosing (about 16 points).** A leaderboard delivers the program with the highest claimed score, and early claims were 27 to 89 points too high. Each board held a program scoring 25 to 34 and delivered one scoring 14. The scores on the board could not help: each was made on the runs that existed when the program was submitted, so no two were made on the same evidence.

## What is kept from version 1, and what is dropped

Version 1 gave every agent a line of its own behind walls. On the sequences problem that kept every agent working where a leaderboard's later agents stopped, and it failed its test all the same (11 wins of 16 where 13 were needed).

- **Kept: something of one's own.** Here a line is a part of the map of settings.
- **Dropped: the walls.** On this problem results count only together, and pooling evidence is what the leaderboard gets right. Every run and every program stays open to all.
- **Dropped: jobs and allocation rules.** One part for each agent, in a fixed order. No founders, testers or scouts.

## Two rules

| Rule | What the environment does | What we saw that it answers |
|---|---|---|
| **1. A part of the map of one's own** | The map is divided into twelve parts, one for each agent. Each part has a home setting; a part is every setting nearer to its home than to any other home. An agent's runs must lie in its part: the lab refuses the others at no cost. A setting an experiment line does not name stays at the agent's home. | Agents who arrive together run the same experiment, and all of them anchor on the one setting the brief names. The Staircase test (2026-11-26) found that deciding who does what among agents arriving together recovered 59 percent of that loss. |
| **2. A board that re-tests** | At the end of every round the lab scores every program again on all the runs the group holds by then, with those runs as the program's data. The board shows each program's latest test. At the end the group delivers the top program of the last test, loaded with all the group's runs. | The leaderboards delivered the loudest claim. A program is now judged as a method on the group's evidence, not by the runs its author held or by what its author claims. |

## How the map is divided

The division must not use what I know about the answer (grokking stops along learning rate times weight decay), so it treats the four number settings alike and uses only the ranges and spreads printed in the brief.

- Each of the four number settings is put on a scale from 0 to 1 along its range, as the test's settings are spread: fraction evenly, learning rate, weight decay and init scale by ratio.
- The twelve homes are a Latin hypercube on those four scales: each setting takes each of twelve evenly spaced levels exactly once. Of 2,000 drawn at random, the one whose two closest homes are farthest apart is used.
- Each home also gets one of the twelve pairs of operation and batch size. Those two settings are free everywhere.
- Parts are numbered so that each next one is the farthest from those already numbered, so the four agents of a round are far apart.

## What stays fixed

The problem, the world, the model, the lab tool, three rounds of four, 8 runs and 15 submissions an agent, the goal sentence and the hand-over text. The benchmark's code gains two switches for organizations (divide the map; re-test the programs) and one hook for tasks (what a part is).

## What would count against it

- A plain script with no agents, given 96 random runs, scores 41. An environment that only reaches that has stopped the leaderboard's waste; it has not shown that agents' judgment adds anything on a problem this size.
- The test changes two things at once. A measurement without agents (`first/retest_old.py`) says what the second rule alone would have delivered from last night's leaderboards.
- One agent can hold all 96 runs in one session. Whether a hundred agents are worth more than twelve is a later question, for the same map with more agents.
