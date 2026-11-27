"""What a task is. Every task subclasses `Task`; the list of tasks is in `orgbench/tasks/__init__.py`.

A task is a research problem with an objective score. It draws secret worlds
from a seed, tells agents what the problem is, gives them files to start from,
and scores the programs they submit. Everything else (budgets, the record, the
board, the brief's goal statement, the final selection) belongs to the
framework, so a task never needs to know which organization is running it.

A world is a JSON-able dict holding at least "seed" and "sets": named lists of
cases. "held" (the truth, never shown) is required; "verify" (a larger set for the
verifier) is optional. What the practice score shown to agents is measured on is
the task's business: the workshop has a "practice" set, the machine tasks
cross-validate a program on the measurements it was submitted with.
"""
import ast
from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Limits:
    """What one session (one unit of budget) may spend. The lab enforces every count."""
    submissions: int = 15
    experiments: int = 0          # measurements, for tasks that offer them
    verify_cost: int = 3          # submissions a new verification uses, when the organization turns the verifier on
    cpu_seconds: float = 2.0      # CPU a submitted program may use per run (the task says per what)
    dollars: float = 3.0          # hard cap on a real agent's spending
    timeout: int = 2700           # wall-clock seconds for the whole session

    def scaled(self, units):
        """The limits of one session worth `units` sessions: every allowance times `units`.
        The CPU limit of a program run and the price of a verification do not change."""
        return replace(self, submissions=self.submissions * units, experiments=self.experiments * units,
                       dollars=self.dollars * units, timeout=self.timeout * units)


@dataclass
class Evaluation:
    """One program scored on one set of cases."""
    score: float                  # 0 = the starting point, 100 = the reference; floor -100; rounded to 0.1
    feedback: str                 # what the agent is shown (only ever shown for the practice set)
    values: list                  # one value per case, from which `Task.rescore` recomputes the score on a subset
    log: dict = field(default_factory=dict)    # further facts kept in the record, never shown


class Task:
    """The interface. Subclasses set the attributes and implement the methods marked as required."""

    name = ""                     # short identifier, as listed in orgbench/tasks/__init__.py
    subject = "problem"           # what agents work on, in the fixed goal statement ("this workshop")
    owner = "owner"               # who uses the result, in the fixed goal statement ("the workshop")
    cases = "cases"               # what one test instance is called in the brief ("episodes")
    program_file = "program.py"   # the file name a submission is stored and run under
    entry = "main"                # the top-level function every program must define
    limits = Limits()             # per-session limits
    practice_note = "Practice scores can flatter a program, so think about how much."   # in the hand-over text
    fake_agent = None             # the scripted stand-in agent: a script's path, or [path, arguments...]
    experiments_at_once = 1       # lines of one experiment file the lab runs side by side, for slow experiments
    slow_world = False            # build_world also takes `cache` (a folder that keeps finished work, so an
                                  # interrupted build resumes) and `log` (told the progress); the worlds command passes both
    fake = False                  # its measurements are made up (tests, rehearsals): real agents are never run on it

    # ── required ──
    def build_world(self, seed):
        """The secret world for this seed. Deterministic in everything except reference costs found by timed search
        and real measurements. A world built from fake measurements says "fake": true."""
        raise NotImplementedError

    def brief(self, world):
        """The task description an agent reads first. Only the task: no goal statement, nothing about organization."""
        raise NotImplementedError

    def evaluate(self, world, submission_dir, which):
        """Score the program in `submission_dir` for `which`: "practice" (the score shown to the agent),
        "held" or "verify" (sets of the world); returns an Evaluation.
        Raises sandbox.SandboxError when the lab, not the program, failed (the submission is then refunded)."""
        raise NotImplementedError

    def rescore(self, world, which, values, picks):
        """The score on the cases at positions `picks` (repeats allowed) of set `which`, from an Evaluation's values."""
        raise NotImplementedError

    # ── optional ──
    def starting_files(self, world):
        """Public files placed in every agent's folder: {file name: text}. Never the world itself."""
        return {}

    def check(self, code):
        """Reject a program that cannot run at all, before anything is charged. Raises ValueError."""
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            raise ValueError(f"syntax error, nothing was run and no submission was used: line {e.lineno}: {e.msg}")
        if not any(isinstance(n, ast.FunctionDef) and n.name == self.entry for n in tree.body):
            raise ValueError(f"the program must define a top-level function {self.entry}(...); nothing was run")

    def agent_context(self, world, agent_index, whole_budget):
        """Private access for one agent, for tasks where agents differ in what they can reach.
        A dict; its "brief" text, if any, is added to that agent's task description. `whole_budget`
        is True when this one session holds the organization's entire budget. When the organization divides
        the map, the runner adds "part" (the agent's part, from 0) and "division" (what `division` returned)."""
        return {}

    def brief_for(self, world, context):
        """The task description for one agent, given its context (see `agent_context`). Default: `brief`."""
        return self.brief(world)

    def division(self, world, n, seed):
        """The space of experiments divided into n parts, for organizations that give each agent a part of its own:
        a list of n JSON-able dicts, each with at least "label" (one line naming the part, shown on the board) and
        "brief" (what the agent holding that part is told). Deterministic in (n, seed). `experiment` refuses a
        request outside the agent's part."""
        raise ValueError(f"{self.name} has no map to divide")

    def experiment(self, world, context, request, programs):
        """Run one measurement for an agent. `request` is one line of its experiment file, as a
        list of words; `programs` are the public entries of the programs it submitted or fetched
        and may still see (for tasks that unlock experiments by results). Returns a dict with
        "text" (the line shown to the agent) and "data" (the measurement as data.json shares it); the
        record keeps the whole dict. Raises ValueError to refuse the request, which is then not counted.
        With `experiments_at_once` above 1 it is called from several threads at once."""
        raise ValueError("this task has no experiments")

    def tag(self, entry):
        """A short label for a record entry (an approach, a gauge), or None. For a submission
        the entry carries the program text under "code"; for an experiment, the request."""
        return None

    def labels(self, world):
        """Every label an experiment can have, in order, so the board can show how many
        measurements each has (including none)."""
        return []
