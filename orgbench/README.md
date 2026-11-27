# orgbench

A benchmark for comparing ways of organizing groups of AI research agents. Every
organization gets the same task, the same secret worlds and the same budget (12
agent sessions, at most 6 rounds); the benchmark scores the one answer each
organization delivers on cases no agent ever saw. Why and what exactly: `SPEC.md`.

**Tasks.** `workshop` (write the rule that decides which job a machine does next) and
two tasks on one generator of hidden machines: `gauges` (twelve gauges, each with its
own rule; work that splits) and `staircase` (six stages, each depending on the one
before, opened one by one; a long chain). A third, `labs` (one rule, each agent's lab
with its own fixed site conditions), was retired on 2026-11-25: it is trivial once the
labs' data are pooled. Its module remains in `tasks/machine/` but is not registered.
`grokking` is a hidden machine that is real: whether and when a small transformer groks
under six training settings; every experiment is a real training run, made by the lab.

**Organizations.** `solo_long` (one agent with the whole budget), `independent` (twelve
agents, no contact), `open_board` (three rounds of four, everyone sees everything) and
`keiretsu` (four groups of three, one member per round, groups see only their own work
until each group's best program is shown to all before the last round).

Standard library only, Python 3.10 or later, nothing to install. Agent programs run
only in Docker (image `python:3.12-slim`). Real agents need the `claude` CLI, signed in.

## Commands

Run everything from the repository root.

    python3 -m orgbench doctor                                    # Docker, the image, claude sign-in, worlds
    python3 -m orgbench worlds workshop --convert results/sched   # the prototype's four worlds, in seconds
    python3 -m orgbench worlds gauges --seed 1                    # a machine world, in under a second
    python3 -m orgbench calibrate staircase --seeds 10            # scripted fitters on fresh worlds, no agents
    python3 -m orgbench selftest                                  # sandbox containment checks, no agents
    python3 -m orgbench run --task workshop --worlds world0,world1 --agent scripted --out results/orgbench/runs/e2e
    python3 -m orgbench run --task gauges --worlds seed1 --agent scripted --out results/orgbench/runs/machine
    python3 -m orgbench report results/orgbench/runs/e2e
    python3 -m unittest discover orgbench/tests                   # about 90 seconds; Docker tests skip without Docker

`run` runs every organization (`--orgs all`, or a comma-separated list) on every
named world (`--worlds all` is the default), four colonies at a time (`--parallel`),
then prints the report. `--agent scripted` uses the task's free stand-in;
`--agent claude` launches real Claude Code sessions (`--model`, default
`claude-sonnet-5-5`) and spends usage. A workshop world can also be built from a seed:

    python3 -m orgbench worlds workshop --seed 633464902 --out DIR

That writes `DIR/workshop/seed633464902.json` (without `--out`, into
`results/orgbench/worlds/`) and takes about 25 minutes of a 12-core laptop. The
episodes are exactly the prototype's for that seed; the reference costs come from a
timed search, so they differ slightly from run to run. Machine worlds are exact.

**Grokking.** `worlds grokking --seed N` trains 600 networks, about an hour; finished runs
are kept in `seedN.cache/` beside the world, so running the command again resumes. Training
runs, of worlds and of experiments, take lanes: at most `ORGBENCH_LANES` ("CPU GPU", default
"10 0") at once on the machine, across every orgbench process. With `ORGBENCH_GROKKING_FAKE=1`
every training run is a made-up one that needs no PyTorch, for tests and rehearsals:

    ORGBENCH_GROKKING_FAKE=1 python3 -m orgbench worlds grokking --seed 901
    ORGBENCH_GROKKING_FAKE=1 python3 -m orgbench run --task grokking --orgs open_board --worlds seed901 --agent scripted --out results/orgbench/runs/grokking/rehearsal

Such worlds and experiments say `"fake": true`; `run` refuses real agents on them, and refuses
a world whose measurements (fake or real) differ from the run's.

**Interrupting and resuming.** Ctrl-C or `kill` stops the run and every process it
started (agents, their commands, sandbox containers). Run the same command again
to resume: finished sessions are kept, a session cut off midway starts again with
what is left of its allowances. Only `kill -9` leaves processes behind.

**Reading the report.** Differences between organizations are paired by world. The
90% interval from resampling worlds is shown from 2 worlds on; a verdict ("counts",
"does not count") only when every task has at least 6 worlds, otherwise "too few worlds".

## What an agent can do

Its only command is `python3 lab.py`: `submit`, `board`, `fetch`, `handover`, `status`,
plus `verify` where the organization turns the verifier on (a new verification uses 3
submissions; a lookup is free) and, on the machine tasks, `experiment FILE` (one
experiment per line, each using one of the session's experiments) and `data`.
Measurements are record entries like any other, seen as the organization allows:
`data` saves those the agent holds as `data.json`: the ones it may see, and the ones that
came with a program it fetched (a program is stored with its author's data). A submitted program gets a copy of
its author's `data.json` beside it and may read it when it runs (to fit a model when it
is loaded); every later run of that program uses the same copy. The board shows how many
measurements each gauge, lab or stage has.

**Practice scores.** On the workshop a submission is scored on 24 practice episodes. On
the machine tasks the practice score never touches the truth (shown truth-based scores
let agents read the hidden rules through probe programs): the lab cross-validates the
program on its own `data.json`, hiding a quarter of the measurements at a time (folds
balanced within each gauge, lab or stage, by measurement number), loading the program
fresh with the rest in a container of its own, and scoring its predictions of the hidden
noisy readings. A gauge, lab or stage with fewer than 8 measurements counts as 0, and the
practice score is the mean over all of them, so it says nothing about what the agent holds
no measurements for. The staircase gate uses this score. Only the verifier and the hidden
held-out score compare a program with the truth.

## Where things are

- Worlds (secret): `results/orgbench/worlds/TASK/NAME.json`. They never enter an agent's folder.
- A run: `OUT/TASK/ORGANIZATION/WORLD/` holds `record.jsonl` (the colony's record), `subs/ID/`
  (every program submitted, with its `data.json` on the machine tasks) and
  `sessions/AGENT.json` (each session's brief and output).
- Agent folders: `$TMPDIR/orgbench-agents/` by default (`--work`). They must be outside any
  repository, so an agent cannot read the project, and hold only the task's starting files,
  `lab.py` and the lab's address.

The record is an append-only file of JSON events and the only state: the board, every
agent's remaining allowances, what is finished and the scores are all computed from it.
Event kinds: `colony_start`, `session_start`, `submission`, `sandbox_failure`, `fetch`,
`verified`, `verify_lookup`, `experiment`, `handover`, `session_end`, `hook`, `round_end`,
`selection`, `colony_end`. Held-out scores sit under each submission's `secret` key, which
organizations never see.

## Add a task

1. Make a folder `orgbench/tasks/NAME/` with a subclass of `Task` (`orgbench/task.py`):
   set `name`, `subject`, `owner`, `cases`, `program_file`, `entry`, `limits` and
   `fake_agent`, and write `build_world(seed)`, `brief(world)`,
   `evaluate(world, submission_dir, which)` and `rescore(...)`. Add `starting_files`,
   `agent_context`, `experiment`, `tag` or `labels` if the task needs them.
2. Put the code that runs a program inside the container in a folder of its own and call
   `sandbox.run(that_folder, submission_dir, payload)` from `evaluate`.
3. Write the scripted stand-in (`fake_agent`): a script that uses only `python3 lab.py ...`.
4. Add one line to `orgbench/tasks/__init__.py`.
5. Build worlds with `python3 -m orgbench worlds NAME --seed N` and try a free run with `--agent scripted`.

A new machine task is smaller: subclass `MachineTask` (`tasks/machine/base.py`) with
`draw_rules`, `measure`, a brief and a `calibration`, as `gauges.py` does.

## Add an organization

1. Write `orgbench/organizations/NAME.py` with a subclass of `Organization`
   (`orgbench/organization.py`): set `name` and `text` (added to every brief) and write
   `schedule(budget)`. Override `can_see`, `rank`, `between_rounds` or `select`, or set
   `verifier = True`, only if it differs from the default.
2. Add one line to `orgbench/organizations/__init__.py`.
3. Run the tests (every schedule is checked against the budget) and a free run with `--agent scripted`.

An organization never learns which task it runs, and adds to the brief only: the
framework writes the task's description, the tool, the organization's text, then the
fixed goal statement (one form for a single agent, one for several) and the hand-over
instructions (`orgbench/brief.py`).

## Files

    cli.py, __main__.py     the commands
    task.py                 the Task interface, Limits, Evaluation
    organization.py         the Organization interface, Budget, AgentSpec, schedule validation
    record.py               the record: append-only JSONL, replayed on resume
    lab_server.py           the lab: budgets, board, verifier, experiments, data, record writing, HTTP
    agent_tool/lab.py       the one command an agent may run, copied into its folder
    sandbox.py              runs a task's harness in the locked-down container
    children.py             starts every child process, stops them all on exit
    agents.py               the real claude session and the scripted stand-in; the retry rule
    brief.py                what every agent is told, in a fixed order, with the fixed goal
    runner.py               one colony: rounds, sessions, hooks, selection, scores; resumable
    scoring.py, report.py   the two scores, the reading rule, process measures; the report
    tasks/workshop/         the Workshop task, its worlds, harness, stand-in and self-test
    tasks/machine/          the machine generator (rules.py), the shared task (base.py), gauges.py,
                            labs.py, staircase.py, their briefs, harness, the generic fitter
                            (fit.py), calibration and the stand-in
    tasks/grokking/         the grokking task: its settings (space.py), the trainer, lanes, the
                            measurement and its fake, the brief and the stand-in
    organizations/          the four organizations
    tests/                  unittest tests, with a tiny stub task that needs no Docker
