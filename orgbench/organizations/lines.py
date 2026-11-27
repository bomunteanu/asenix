"""Lines, the environment's first version (ENVIRONMENT.md): the group's work is kept by line, one way
of attacking the problem worked on by one agent at a time, and every agent is given one line and one
job. Rounds of four. Round one: four founders, each on its own line, unable to see one another. Every
later round: one agent on the line holding the group's best program; one scout opening a new line;
the other places go first to new lines, which get their second agent before anything else, then, when
the round just finished brought no new best, to a second scout, then to the older lines whose last ten
programs improved them most. An agent sent to an older line that has gone programs without improving
since its last session tests it; otherwise it develops it.

There are walls between lines: an agent can fetch and hand over only its own line's programs, and
`board` lists only its own line. Above that, `board` shows a page of counts the lab computes for every
line (a founder sees only its own row, since the other founders' lines are being founded at the same
time). The first pilot ran without walls and every line ended up returning the leader's answer."""
from dataclasses import replace

from ..organization import AgentSpec, Organization
from . import counts

TEXT = """Other researchers are working on the same problem, and the group's work is kept by line. A line is one way of attacking the problem, worked on by one researcher at a time. `board` shows every line: its idea in its founder's words, its best score, how many programs it has tried and how many of its recent programs improved it. It also lists every program of your own line, including the ones that failed, and your line's hand-over notes. `fetch ID` saves a program of your own line into your folder. Other lines' programs cannot be fetched: each line has to show what its own idea can do.

The counts on the board are facts. The notes are opinions. A line that has gone many programs without improving has not been shown to be finished: the board reports how long this group has waited between improvements before.

You are given one line and one job for this session, below. The group's best program in the end depends on its lines: a line that overtakes the leader adds to it, and so does a fair test showing that a line has stopped paying. Stay on your line for the whole session and use your submissions on it."""

FOUNDER = """YOUR JOB: found a line. Nothing has been tried yet. The other researchers starting now are each founding a line of their own; you do not see their work and they do not see yours. Choose one way of attacking the problem and develop it through your submissions. Begin your hand-over note with the line's idea in one sentence, then what you tried and what happened, with numbers."""

DEVELOPER = """YOUR LINE: {line}. YOUR JOB: develop it. {record} Start from its best program and its notes and push it further. In your hand-over note say what you tried and what happened, with numbers."""

TESTER = """YOUR LINE: {line}. YOUR JOB: test whether it has really stopped improving. It has gone {wait} without an improvement, and its notes give reasons. Treat those reasons as claims to be tested, not as facts. Work out what the earlier programs did not try (larger changes, other settings, another way of using the same idea) and try that. If you improve the line, the claim is refuted. If you do not, record exactly what you tried and how many times, so the next reader can judge the odds."""

SCOUT = """YOUR LINE: {letter}, which you are opening. YOUR JOB: open a new line. The board lists the lines that exist. Find a way of attacking the problem that differs in kind from all of them, not a variation of one, and prefer a bold idea to a safe one. A new line is first in turn for another researcher whatever it scores, so it is not measured against the leader yet: it is measured by whether it works and is still improving when you hand it over. Begin your hand-over note with the line's idea in one sentence."""

HEADING = "LINES (each is one way of attacking the problem; the lab computes the counts)"
COLUMNS = ("line", "best score", "best program", "programs", "improved, of last 10", "programs since last improvement",
           "idea, in its founder's words")
NEW = "  (new: first in turn for another researcher)"


def letter(group):
    """A line's name: 0 -> A, 25 -> Z, 26 -> AA, ..."""
    out, g = "", group + 1
    while g:
        g, k = divmod(g - 1, 26)
        out = chr(ord("A") + k) + out
    return out


def first_sentence(text):
    """Up to the first '. ' or line break, without a closing full stop, at most 160 characters."""
    rows = text.strip().splitlines()
    first = rows[0].split(". ")[0].strip() if rows else ""
    return (first[:-1] if first.endswith(".") else first)[:160]


def lines(history, visible=None):
    """Every line with a session, in group order, and its counts. `visible`: a predicate on events;
    when given, only the submissions and hand-overs it accepts are counted."""
    shown = visible or (lambda e: True)
    found = {}
    for e in history:
        if e["kind"] == "session_start" and e.get("group") is not None:
            line = found.setdefault(e["group"], {"agents": [], "roles": []})
            if e["agent"] not in line["agents"]:             # a resumed session starts twice
                line["agents"].append(e["agent"])
                line["roles"].append(e.get("role", ""))
    out = []
    for g in sorted(found):
        agents, roles = found[g]["agents"], found[g]["roles"]
        subs = sorted((e for e in history if e["kind"] == "submission" and e["group"] == g and shown(e)), key=lambda e: e["id"])
        gains, top = [], None
        for s in subs:                                      # higher than every earlier program of the line
            gains.append(top is not None and s["practice"] > top)
            top = s["practice"] if top is None else max(top, s["practice"])
        record = counts.overall(subs)                       # its `current` is the programs after the last gain
        handed = [e["note"] for e in history if e["kind"] == "handover" and e["agent"] == agents[0] and shown(e)]
        idea = ((first_sentence(handed[-1]) if handed else "")
                or (" ".join(subs[0]["note"].split())[:90] if subs else "")
                or "(no description yet)")
        out.append({"group": g, "letter": letter(g), "agents": agents, "roles": roles, "sessions": len(agents),
                    "new": len(agents) == 1, "subs": subs, "count": len(subs), "best": record["best"],
                    "best_id": record["best_id"], "gains": gains, "last10": sum(gains[-10:]), "window": min(10, len(subs)),
                    "since": record["current"],
                    "last_session_improved": any(gain for s, gain in zip(subs, gains) if s["agent"] == agents[-1]),
                    "idea": idea})
    return out


def track(line):
    """A line's recent record as a developer reads it."""
    if line["window"] == 0:
        return "It has no program yet, only its founder's notes."
    if line["window"] == 1:
        return "It has one program so far."
    return f"It improved in {line['last10']} of its last {line['window']} programs."


def _sent(spec, line):
    """An agent sent to an existing line. It tests the line if the line is not new, its last session brought
    no improvement and it has gone at least one program without one; otherwise it develops it."""
    name = f"{line['letter']} ({line['idea']})"
    if not line["new"] and not line["last_session_improved"] and line["since"] > 0:
        return replace(spec, group=line["group"], role="tester",
                       brief=TESTER.format(line=name, wait=counts.plural(line["since"], "program")))
    return replace(spec, group=line["group"], role="developer", brief=DEVELOPER.format(line=name, record=track(line)))


class Lines(Organization):
    name = "lines"
    text = TEXT
    board_title = "Your line's programs, oldest first:"
    board_rows = 200
    board_once = False            # every run of a program is an attempt of the line, so each is listed
    note_rows = 8

    def schedule(self, budget):
        return [[AgentSpec(i) for i in range(r * 4, r * 4 + 4)] for r in range(budget.sessions // 4)]

    def assign(self, specs, history):
        starts = [e for e in history if e["kind"] == "session_start"]
        if not starts:
            return [replace(s, group=i, role="founder", brief=FOUNDER) for i, s in enumerate(specs)]
        n, r = len(specs), len({e["round"] for e in starts})
        table = lines(history)
        subs = [e for e in history if e["kind"] == "submission"]
        leader = table[0]
        if subs:
            top = counts.overall(subs)["best_id"]
            group = next(e["group"] for e in subs if e["id"] == top)
            leader = next(line for line in table if line["group"] == group)
        rounds = counts.rounds_of(history)

        def best_by(last):
            """The best practice score among programs by agents of rounds up to `last`, or None."""
            return max((e["practice"] for e in subs if rounds.get(e["agent"], last + 1) <= last), default=None)
        before, after = best_by(r - 2), best_by(r - 1)
        stall = r >= 2 and before is not None and after is not None and before >= after
        rest = [line for line in table if line is not leader]
        waiting = [line for line in rest if line["new"]]              # new lines, oldest first
        old = sorted((line for line in rest if not line["new"]),
                     key=lambda line: (-line["last10"], line["best"] is None, -(line["best"] or 0), line["group"]))
        free = n - 1                                                  # the places after the one on the leader
        scouts = min(1, free)                                         # always one scout
        seconds = waiting[:free - scouts]                             # a new line's second agent comes before a second scout
        left = free - scouts - len(seconds)
        if stall and left:                                            # after a stall, a second scout, if no new line waits for the place
            left -= 1
        chosen = seconds + old[:left]
        scouts = free - len(chosen)                                   # places no line is sent to go to scouts
        fresh = max(line["group"] for line in table) + 1
        return ([_sent(specs[0], leader)]
                + [replace(s, group=fresh + k, role="scout", brief=SCOUT.format(letter=letter(fresh + k)))
                   for k, s in enumerate(specs[1:1 + scouts])]
                + [_sent(s, line) for s, line in zip(specs[1 + scouts:], chosen)])

    def can_see(self, viewer, entry, history):
        return entry["group"] == viewer.group

    def lists(self, viewer, entry, history):
        return entry["group"] == viewer.group

    def rank(self, entries, history):
        return sorted(entries, key=lambda e: e["id"])

    def front_page(self, viewer, history):
        founder = viewer.role == "founder"                       # the page covers every line, except for a founder
        table = lines(history, (lambda e: e["group"] == viewer.group) if founder else None)
        if founder:
            table = [line for line in table if line["group"] == viewer.group]
        rows = [list(COLUMNS)]
        for line in sorted(table, key=lambda line: (line["best"] is None, -(line["best"] or 0), line["group"])):
            mine, has = line["group"] == viewer.group, line["count"] > 0
            rows.append([line["letter"] + ("*" if mine else ""),
                         str(line["best"]) if has else "-", str(line["best_id"]) if has else "-", str(line["count"]),
                         str(line["last10"]) if has else "-", str(line["since"]) if has else "-",
                         line["idea"] + (NEW if line["new"] and not mine else "")])
        widths = [max(len(row[c]) for row in rows) + 2 for c in range(len(COLUMNS) - 1)]
        page = [HEADING] + ["".join(cell.ljust(w) for cell, w in zip(row, widths)) + row[-1] for row in rows] + ["* your line"]
        if not founder:
            tested = [(line, agent) for line in table for agent, role in zip(line["agents"], line["roles"]) if role == "tester"]
            broken = sum(any(gain for s, gain in zip(line["subs"], line["gains"]) if s["agent"] == agent) for line, agent in tested)
            subs = [e for e in history if e["kind"] == "submission"]
            page += [counts.sentence(subs), f"So far: {counts.plural(len(table), 'line')} opened, "
                                            f"{counts.plural(len(tested), 'stall')} tested, {broken} of them broken."]
        return "\n".join(page)
