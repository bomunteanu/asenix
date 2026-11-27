"""What an organization is. Every organization subclasses `Organization`; the list is in
`orgbench/organizations/__init__.py`.

An organization takes a task and a budget and returns one answer. It may
choose exactly five things (SPEC section 3), and this class has these hooks
for them:

1. schedule      `schedule`: how sessions are arranged in rounds;
2. visibility    `can_see`: what each agent may see of the record, and when (fetch, hand over, verify);
                 `lists`: which of those `board` lists;
3. assignment    what each agent is told its job is: the group, role and brief of each AgentSpec, set in
                 `schedule` and, at the start of each round from the record so far, in `assign`;
4. record        `rank`: how the board orders the programs it lists; `between_rounds`: anything added to the
                 record between rounds (such as making programs visible); `front_page`: a page `board`
                 computes from the record; `board_title`, `board_rows`, `note_rows`: how `board` lists the rest;
5. selection     `select`: which program is the colony's final answer.

Plus two switches: whether the verifier is on, and `waits`: which agents get
the `wait` command. An organization may also ask for the task's map of experiments
to be divided, one part per agent (`divides`), and for the lab to re-test every
program at the end of every round on all the colony's measurements (`retests`).
Everything else is fixed by the framework. An organization
never learns which task it is running: the same organization runs on every
task. It sees the record only through public events (dicts with a "kind";
secret scores removed).

Events an organization may look at: "submission" (id, agent, group, practice,
note, sha, tag), "handover" (agent, group, id, estimate, low, high, note),
"verified" (id, sha, score), "experiment" (agent, group, tag), "refused" (agent,
group, request, error), "hook" (whatever `between_rounds` returned), "assignment"
(round, specs: what `assign` changed), the runner's "session_start" (agent, round,
group, role)/"session_end" and "division" (seed, parts), and the lab's "retest"
(round, id, ids, score, measurements)/"retested" (round, programs, measurements).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Budget:
    """What every organization gets per world (SPEC section 4)."""
    sessions: int = 12            # units of agent session
    rounds: int = 6               # rounds at most; a round is a batch of sessions running at the same time


@dataclass(frozen=True)
class AgentSpec:
    """One session in a schedule."""
    index: int                    # unique within the colony; the agent is called a<index>
    units: int = 1                # how many sessions' worth of budget it holds (its limits are multiplied by this)
    group: int | None = None      # for organizations that split agents into groups
    brief: str = ""               # what this agent alone is told about its job, added to the organization's text
    role: str = ""                # what kind of job this session has; recorded, not shown by the framework

    @property
    def name(self):
        return f"a{self.index}"


class Organization:
    name = ""
    text = ""                     # added to every agent's brief, after the tool and before the goal
    verifier = False              # whether agents may use the verifier
    board_title = ""              # a heading `board` prints above the programs it lists; empty: none
    board_rows = 8                # how many programs `board` lists
    note_rows = 8                 # how many hand-over notes `board` lists
    board_once = True             # whether `board` lists identical programs once (the earliest in its order)
    retests = False               # whether the lab scores every program again at the end of every round, on all the
                                  # colony's measurements, the board shows that score, and the owner gets the selected
                                  # program loaded with all the measurements

    def schedule(self, budget):
        """The rounds: a list of lists of AgentSpec. Required."""
        raise NotImplementedError

    def divides(self, budget):
        """Into how many parts the task's map of experiments is divided, one per agent; 0: not divided. With n parts,
        `assign` must give every agent its part as its `group`, an int from 0 to n-1. Default: 0."""
        return 0

    def assign(self, specs, history):
        """Called once at the start of each round, before its sessions start, with that round's specs
        from `schedule` and the public record so far. Returns the specs to run: the same indexes and
        units in the same order, with `group`, `role` and `brief` filled in. Default: unchanged."""
        return specs

    def can_see(self, viewer, entry, history):
        """May agent `viewer` (an AgentSpec) see this submission, hand-over or experiment now?"""
        return True

    def lists(self, viewer, entry, history):
        """Does `board` list this submission or hand-over note for agent `viewer`? `can_see` still decides
        what may be fetched, handed over and verified. Default: whatever it can see."""
        return self.can_see(viewer, entry, history)

    def waits(self, spec):
        """Does agent `spec` get the `wait` command, which holds until a program better than the best one
        there was when its session started appears on its board? Default: no."""
        return False

    def front_page(self, viewer, history):
        """Text printed at the top of `board` for agent `viewer`, computed from the record. Default: none."""
        return ""

    def rank(self, entries, history):
        """The order in which the board lists the programs an agent may see. Default: best practice score first."""
        return sorted(entries, key=lambda e: -e["practice"])

    def between_rounds(self, finished, total, history):
        """Called after round `finished` (0-based) of `total`, before the next starts. Returns dicts
        to add to the record as "hook" events, for `can_see`, `rank` or `select` to use later."""
        return []

    def select(self, history):
        """The id of the submission handed to the owner, or None. Default: of each agent's latest
        hand-over, the one with the highest claimed score."""
        latest = {}
        for e in history:
            if e["kind"] == "handover":
                latest[e["agent"]] = e
        if not latest:
            return None
        return max(latest.values(), key=lambda h: h["estimate"])["id"]


def validate(schedule, budget):
    """Raise ValueError unless the schedule fits the budget. Returns the schedule."""
    if not isinstance(schedule, list) or not schedule:
        raise ValueError("a schedule is a non-empty list of rounds")
    if len(schedule) > budget.rounds:
        raise ValueError(f"{len(schedule)} rounds; the budget allows at most {budget.rounds}")
    seen, units = set(), 0
    for r, specs in enumerate(schedule):
        if not isinstance(specs, list) or not specs:
            raise ValueError(f"round {r} has no sessions")
        for s in specs:
            if not isinstance(s, AgentSpec):
                raise ValueError(f"round {r} holds {s!r}, not an AgentSpec")
            if not isinstance(s.units, int) or s.units < 1:
                raise ValueError(f"agent {s.name} has {s.units!r} units; each session needs a whole number, at least 1")
            if s.index in seen:
                raise ValueError(f"agent index {s.index} appears twice")
            seen.add(s.index)
            units += s.units
    if units > budget.sessions:
        raise ValueError(f"the schedule uses {units} session units; the budget allows {budget.sessions}")
    return schedule
