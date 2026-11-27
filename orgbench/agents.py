"""How an agent session is launched. Two kinds of agent, one contract: a command run in
the agent's folder, with the brief, that uses the lab only through `python3 lab.py`.

- ClaudeAgent: a real Claude Code session. It may run exactly one command,
  `python3 lab.py ...`, and read, write and edit files in its own folder, except
  lab.py itself and its settings, which it may only read.
- ScriptedAgent: a stand-in script (the task's `fake_agent`) that spends nothing.

`run_session` adds the retry rule: one retry, 30 seconds later, and only if the
session neither submitted nor handed over (a sign-in or rate-limit failure). A
session that hands over without submitting has made its choice: that is not a failure.
"""
import json
import os
import sys
import time

from . import children


def clean_env():
    """A plain environment. The desktop app's own variables make a child `claude` expect
    the app to manage its sign-in, which fails: the CLI must use its own."""
    return {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG") if k in os.environ}


def session_env():
    """The environment of an agent session: the plain one, with the CLI's background runs switched off.
    A session that starts a submission in the background and then stops "to wait" has ended, and
    the rest of its budget is lost (three Workshop sessions did this on 2026-11-26). Its shell may wait an hour
    for a command: a file of experiments that train networks takes minutes, and the default cuts it off at two."""
    return {**clean_env(), "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
            "BASH_DEFAULT_TIMEOUT_MS": "3600000", "BASH_MAX_TIMEOUT_MS": "3600000"}


PROTECTED = ("lab.py", ".lab")     # the one command an agent may run, and its settings: an agent may read them, never change them


class ClaudeAgent:
    kind = "claude"
    retries = 1

    def __init__(self, model="claude-sonnet-5-5"):
        self.model = model

    def command(self, brief, limits):
        return ["claude", "-p", brief, "--model", self.model, "--restricted", "--strict-mcp-config",
                "--permission-mode", "dontAsk", "--max-budget-usd", str(limits.dollars),
                "--output-format", "json", "--no-session-persistence",
                "--tools", "Bash,Read,Write,Edit",
                "--allowedTools", "Bash(python3 lab.py *)", "Read(./**)", "Edit(./**)", "Write(./**)",
                "--disallowedTools", *(f"{tool}(./{name})" for name in PROTECTED for tool in ("Edit", "Write"))]


class ScriptedAgent:
    kind = "scripted"
    retries = 0

    def __init__(self, script):
        """`script`: the path of a Python script, or a list of the path and its arguments."""
        self.script = [script] if isinstance(script, str) else list(script)

    def command(self, brief, limits):
        return [sys.executable, *self.script]


def run_session(agent, folder, brief, limits, touched):
    """Run one session in `folder`. `touched()` says whether it has used the lab yet.
    Returns what happened: exit code, seconds, attempts, and the agent's JSON report if it gave one."""
    t0, attempts = time.time(), 0
    while True:
        attempts += 1
        code, out, err = children.run(agent.command(brief, limits), cwd=folder, env=session_env(), timeout=limits.timeout)
        if attempts > agent.retries or touched():
            break
        children.pause(30)
    result = {"exit": -1 if code is None else code, "timed_out": code is None, "seconds": round(time.time() - t0, 1),
              "attempts": attempts, "stderr": (err or "")[-2000:]}
    try:
        report = json.loads(out)
    except (ValueError, TypeError):
        report = None
    if isinstance(report, dict):
        result["report"] = report
    else:
        result["stdout"] = (out or "")[-4000:]
    return result
