"""Counts an organization computes from the public record and shows agents as facts. Pure functions:
each takes public events, never raises on an empty record, and knows nothing about the task."""


def rounds_of(history):
    """{agent name: the round it ran in}, from the runner's session_start events."""
    return {e["agent"]: e["round"] for e in history if e["kind"] == "session_start"}


def overall(subs):
    """The group's track record over these submission events, walked in id order. The first program
    sets the first record; `improved` counts the records after it; `longest` is the most programs
    strictly between two consecutive records (None with fewer than two records); `current` is the
    number of programs after the last record."""
    subs = sorted(subs, key=lambda e: e["id"])
    best = best_id = None
    records = []                                    # positions of the record-setting programs
    for i, e in enumerate(subs):
        if best is None or e["practice"] > best:
            best, best_id = e["practice"], e["id"]
            records.append(i)
    return {"improved": max(len(records) - 1, 0),
            "longest": max(b - a - 1 for a, b in zip(records, records[1:])) if len(records) > 1 else None,
            "current": len(subs) - 1 - records[-1] if records else 0,
            "programs": len(subs), "best": best, "best_id": best_id}


def plural(n, word):
    """'1 program', '3 programs'."""
    return f"{n} {word}" + ("" if n == 1 else "s")


def sentence(subs):
    """The group's track record as agents read it."""
    if not subs:
        return "Nothing has been submitted yet."
    o = overall(subs)
    text = f"The group's best score has improved {plural(o['improved'], 'time')}."
    if o["longest"] is not None:
        return text + (f" The longest wait between two improvements was {plural(o['longest'], 'program')}; "
                       f"the current wait is {o['current']}.")
    return text + f" The current wait since the best was set is {plural(o['current'], 'program')}."
