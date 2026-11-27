"""The colony's record: an append-only file of JSON events, one per line.

It is the single source of truth. The lab and the runner write to it; nothing
is ever changed or removed. Everything else (what is on the board, what each
agent has left, which sessions are finished, the scores) is computed from it,
so reopening the file is all it takes to resume an interrupted colony.

Secret facts (the held-out score of a submission) are kept under an event's
"secret" key. `public()` returns the events without them; that is all an
organization ever sees.
"""
import json
import os
import threading
import time


class Record:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.events = _read(path)
        self._file = open(path, "a")

    def append(self, event):
        """Add one event (a dict with a "kind"), stamped with the time. Returns it."""
        event = dict(event, t=round(time.time(), 2))
        line = json.dumps(event) + "\n"
        with self.lock:
            self._file.write(line)
            self._file.flush()
            self.events.append(event)
        return event

    def of(self, kind):
        """Every event of one kind, oldest first."""
        with self.lock:
            return [e for e in self.events if e["kind"] == kind]

    def public(self):
        """Every event, oldest first, without secret facts."""
        with self.lock:
            return [{k: v for k, v in e.items() if k != "secret"} for e in self.events]

    def close(self):
        self._file.close()


def read(path):
    """The events of a record file, for reading a finished or running colony without writing to it."""
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def _read(path):
    """Load a record for appending. A last line cut short by a crash is dropped, so new events start on a clean line."""
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        return []
    with open(path, "rb") as f:
        raw = f.read()
    keep = raw if raw.endswith(b"\n") else raw[:raw.rfind(b"\n") + 1]
    if len(keep) != len(raw):
        with open(path, "wb") as f:
            f.write(keep)
    return [json.loads(line) for line in keep.decode().splitlines() if line.strip()]
