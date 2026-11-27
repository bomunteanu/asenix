# A benchmark for ways of organizing research agents

Approved for building on 2026-11-25, with one task dropped (Dials, see section 5). The code lives in this folder; see README.md for how to run it.

## 1. Purpose

The question is whether the way a group of AI agents is organized changes how good its research result is. To answer it, organizations must be compared on the same problems, with the same budget, and with a score nobody can argue with.

This document specifies that test bed: several tasks of different kinds, a fixed budget, a fixed way of scoring, and a clear line between what the benchmark holds fixed and what an organization is allowed to change.

## 2. What already exists

I looked for an existing benchmark before designing one. Three searches covered studies that compare multi-agent structures, benchmarks for research agents, and the group-task designs used in human studies. Items marked ✓ I checked myself on arXiv; the rest come from the searches and were not rechecked.

**Nothing found does this job.** The closest work:

| Work | What it does | Why it does not fit |
|---|---|---|
| OpenDGO, Oct 2026 ✓ ([2610.17143](https://arxiv.org/abs/2610.17143)) | A benchmark of agent organizations at matched resources: six domains, three kinds of collaboration, varying who talks to whom and who has which role. | Each task is one question from a fixed public dataset, answered in one conversation among six agents. Nothing accumulates over time. No code link found. |
| The Weight of Teamwork, Oct 2026 ✓ ([2610.24131](https://arxiv.org/abs/2610.24131)) | Independent, ring, star and fully connected teams searching for scientific laws at a fixed number of model calls. | One task type on fixed problems; calls itself a test bed; no code link found. |
| Scaling Discovery Requires Forgetting, Oct 2026 ✓ ([2610.20563](https://arxiv.org/abs/2610.20563)) | One long agent, isolated agents, sharing agents, and sharing agents with periodic fresh starts, at equal budget on four research tasks. | A study of one idea, not a reusable benchmark; one task needs a large GPU. |
| Scaling Discovery through Test-Time Communication, Sep 2026 ✓ ([2609.21032](https://arxiv.org/abs/2609.21032)) | Teams sharing a folder against the same number of independent agents. | Two arms only; fixed tasks. |
| HiddenBench, 2025 ([2505.11556](https://arxiv.org/abs/2505.11556)) | 65 tasks where each agent holds part of the information. | Discussion tasks with a fixed answer; one task type. |
| Silo-Bench, Mar 2026 ✓ ([2603.01045](https://arxiv.org/abs/2603.01045)) | 30 algorithmic tasks with information spread across agents. | Not research-like; budgets not matched. |
| MLE-bench, RE-Bench, MLGym, PaperBench and similar | Research and engineering tasks for one agent. | One agent only; fixed tasks; GPUs and hours per run. |

A position paper, A Society of Researchers, Oct 2026 ✓ ([2610.10468](https://arxiv.org/abs/2610.10468)), argues for explicit institutions for populations of research agents (allocation instead of assignment, diversity kept alive, verification as an institution). Its first listed open problem is comparing organizations under matched compute.

**What the existing work already suggests**, and which matches what we saw:

- One sentence in the brief can outweigh the structure. On a classic network experiment, a one-sentence instruction changed the group's payoff by more than three times the difference between eight network shapes ✓ ([2607.14574](https://arxiv.org/abs/2607.14574)). We saw the same with the judging line.
- How the final answer is chosen can reverse the ranking of structures (The Weight of Teamwork ✓). We saw the same: the best program on the board was not always the one the owner ended up with.
- Groups of agents exchange split information but often fail to combine it (HiddenBench, Silo-Bench ✓).
- Agents built on the same model think alike, and several 2026 studies report that only mixing different models restored variety.

**Group-task designs from human studies not yet tried with language-model agents**, as far as the search found: contact at intervals instead of constantly, and improving one artefact across generations of replaced members. Both are things this benchmark tests.

**What I take from existing work:**

- The three kinds of collaboration from OpenDGO (work that splits into pieces, work where information must be combined, work where each step depends on the last). They become three of the task categories below, which keeps results comparable with the literature.
- Two separate scores, one for what the group produced and one for what it delivered (The Weight of Teamwork).
- A single agent with the whole budget as a reference (several 2026 studies).
- The style of interactive law-discovery tasks (NewtonBench, BoxingGym). Their laws are a fixed, hand-written list, so answers could be memorised; a small generator of fresh laws has to be written.
- Our own harness from today: the lab server, the sandbox, the runner, the verifier.

## 3. What is fixed and what an organization may change

An **organization** takes a task and a budget and returns one answer.

**Fixed by the benchmark:**

- the task, and the secret instance of it (a "world"), identical for every organization;
- the agent: model, tools (one lab command, programs run only in the sandbox), limits per session;
- the total budget (section 4);
- what every agent is truthfully told about the goal: the group's best result is what counts, and an agent is judged on what its session adds to it;
- scoring, on instances no agent ever saw.

**Free for the organization, and nothing else:**

1. **Schedule.** How the sessions are arranged in time: all at once, in rounds, one after another.
2. **Visibility.** What each agent can see of the others' work, and when.
3. **Assignment.** What each agent is told its own job is: the same for all, or roles such as scout or reviewer.
4. **Record.** What the shared record keeps and how it ranks entries: raw scores, verified scores, notes, anything computed from them.
5. **Selection.** How the one final answer is chosen from everything produced.

An organization may add to an agent's brief. It may not remove or contradict the fixed statement of the goal.

**An organization is general.** The same organization runs on every task and contains no logic written for one task. A task may label entries in the record (which gauge a measurement belongs to, for instance), and an organization may use such labels in a general way, such as showing where little work has been done.

## 4. Budget

Every organization gets the same three things per world:

- **12 agent sessions**, each with the same limits. An agent that manages, reviews or picks the final answer is a session and counts.
- **At most 6 rounds.** A round is a batch of sessions running at the same time. Without a limit on rounds, running agents strictly one after another would always carry the most information, and time would look free.
- **A fixed allowance of evaluations**: submissions per session. Where an organization turns the verifier on, a new verification is paid from the same allowance (it uses 3 submissions; looking up a program that is already verified is free). Tasks with experiments also give each session a fixed number of them.

Actual spending is reported beside the score, so an organization that reaches the same result with less work is visible.

## 5. Tasks

Every task is an actual problem with an objective score. Each one is generated fresh from a secret seed, so nothing can be looked up. Checking an answer takes seconds of laptop CPU. One session cannot finish it. The score runs from 0 (the starting point every agent is given) to 100 (a reference no agent is expected to reach).

Each task belongs to a category, and each category is a kind of problem where a different strength of organization should matter.

| | Category | Task | What an agent hands over | Strength it rewards | Status |
|---|---|---|---|---|---|
| A | One hard problem with several possible approaches | **Workshop**: write the rule that decides which job a machine does next | A program | Keeping more than one approach alive | Built and calibrated |
| B | Work that splits into separate pieces | **Twelve gauges**: a machine has twelve gauges, each following its own unknown rule; an experiment reads one gauge | A program predicting all twelve | Dividing the work, pooling measurements | Built; calibrated without agents |
| C | Knowledge split between agents | **Four labs**: one unknown rule, but each agent works in a lab where some settings are stuck at that lab's values | A program predicting the gauge in every lab | Getting every lab's knowledge into the final answer | Built; calibrated without agents |
| D | A long chain | **Staircase**: six stages; a stage can be studied only with a working model of the stage before | A program predicting every stage | Handing work on; depth | Built; calibrated without agents |

Notes on the tasks:

- **Twelve gauges, Four labs and Staircase share one generator.** It draws a hidden machine with knobs and gauges whose rules are random combinations of simple forms, read with noise. The three tasks differ only in structure: separate rules, split access, or gated stages. One code base gives three tasks.
- **Scoring for those three** is prediction error on thousands of unseen settings: 0 is predicting each gauge's average, 100 is the true rule.
- **Their practice score never touches the truth.** It is a cross-validation of the program on the measurements it was submitted with: a quarter hidden at a time, four times over, scored per gauge (lab, stage) against the hidden noisy readings; a gauge with fewer than 8 measurements counts as 0, and the score is the mean over all of them. So it says nothing about what an agent holds no measurements for. The staircase gate uses it too. Only the verifier (paid in submissions) and the hidden held-out score compare a program with the truth.
- **Workshop** is the task run today. On it, colonies that locked onto one approach lost about 10 points in two of four worlds.
- **Dials, the control task of the draft, is dropped.** It needs a different kind of answer (a setting, not a program), and two runs already showed organization makes no difference on it. If a control is wanted later, the machine generator can produce one: a single gauge with a simple rule.
- **Luck in measurement** is a property of each task, not a separate task. A verifier is something an organization may use, paid from its evaluation allowance.

Sizes as built: Twelve gauges has 16 knobs and 28 experiments per session; Staircase has 6 stages of 2 knobs and 20 experiments per session (both had 40 until the reference checkpoint of 2026-11-25, where one agent with the whole budget scored 98 and 97); Four labs had 4 knobs, 2 site conditions and 20 experiments per session and was retired at that checkpoint, because it is trivial once the labs' data sit in one pool (`plans/references.md`); readings carry noise of standard deviation 1 (a tenth of a gauge's spread). They were set by calibration with a scripted fitter (README.md, `calibrate`). The admission tests of section 7 that need agents (5 and 6) were run at the reference checkpoint; `plans/references.md` records the outcome.

## 6. Scoring

**Two scores per colony**, both on unseen instances:

- **Delivered**: the answer the organization's own selection rule hands to the owner. This is the main score.
- **Best produced**: the best answer anywhere in the colony's record. The gap between the two shows how much a selection rule loses.

**Three reference organizations**, always run on the same worlds:

- **One agent with the whole budget.** Answers "why a group at all".
- **Twelve agents with no contact**, best claim wins.
- **Twelve agents on one open board**, three rounds of four.

A new organization is reported as its difference from the best of these three, world by world.

**Reading rule**, fixed here so no experiment needs its own:

- Organizations are compared on identical worlds, as paired differences.
- A difference counts when its 90% interval, from resampling worlds, excludes zero, and only when every task in the comparison has at least 6 worlds; with fewer, the interval is shown without a verdict.
- The headline is the average over the four tasks. The profile by category is reported beside it, because "which organization for which kind of problem" is the more interesting answer.

**Also reported**, because these were the clearest signals today: programs tried per agent, the share of agents handing over something they did not change, the number of distinct approaches alive, and how far claims were from the truth.

**Precision to expect.** In today's runs the difference between two organizations varied between worlds by 5 to 12 points. With 8 worlds per task, a difference of roughly 6 to 8 points shows up within one category, and roughly 4 points in the overall average. Smaller effects will not be visible at this size.

## 7. Admission tests for a task

A task enters the benchmark only when it has passed these, with the evidence kept beside it. Each comes from a mistake made earlier in this project.

1. **Headroom.** One session scores well below 100 and the starting point scores 0.
2. **No shortcut.** A plain script does not reach the top, and the answer cannot be looked up. Nothing an agent is shown may be an instrument stronger than the task's own: in a real-agent checkpoint on Twelve gauges, an agent with no contact reached 63.7 with measurements on only 2 of 12 gauges, by submitting probe programs and reading the per-gauge practice scores, which were then measured against the noise-free truth on fixed settings. A practice score must use only what the submitter holds.
3. **Known luck.** The luck in a score is measured, and the unseen test set is large enough that it is under one point.
4. **Cheap.** A check takes seconds; a session costs about a quarter of a dollar on the CLI's meter.
5. **It can tell organizations apart.** In a small pilot the three reference organizations do not all score the same (except on the control).
6. **The brief works.** A pilot confirms agents work toward the group's result and do not copy and stop.

## 8. Size and cost

| | Sessions | On the CLI's meter | Share of a weekly limit |
|---|---|---|---|
| One organization, all four tasks, 8 worlds each | 384 | about $90 | roughly 8% |
| The three references, once | 1,152 | about $265 | roughly 25% |
| Smoke test, 2 worlds each | 96 | about $22 | roughly 2% |

The share is a rough estimate: today's 300 or so sessions, plus my own work, moved the weekly limit by 7 points.

## 9. Build order

1. The common harness: the organization interface, the budget rule, both scores, the reading rule. Workshop moves onto it.
2. The machine generator and Twelve gauges, with admission tests.
3. Four labs and Staircase, with admission tests.
4. The three reference organizations on all four tasks. That run is the baseline every later organization is compared with.

Each step ends with something checkable, and step 4 is the first large spend.

## 10. Decisions taken

- **Size.** Eight worlds per task is the default; the number is a setting, so a smaller pass is possible at coarser precision.
- **The task list.** Three tasks: Workshop, Twelve gauges, Staircase (Four labs was retired at the reference checkpoint; its module remains but is not registered). Tasks are separate modules, so one can be added or removed without touching the rest.

## 11. Left out on purpose

- **Mixing different models in one colony.** The literature suggests it may matter more than structure. It can be added later as one more thing an organization may choose.
- **Tasks needing a GPU**, such as training a small language model. They are the most realistic and cannot run on a laptop at this price.
