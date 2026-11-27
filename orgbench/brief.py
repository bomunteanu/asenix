"""The text every agent is given. The framework owns it, in this order:

1. the task's description (Task.brief_for, plus any private context the task gives this agent);
2. the tool: the one command the agent may run, and the verifier if the organization turned it on;
3. the organization's text, then this agent's own assignment (AgentSpec.brief), then what the task says
   about the agent's part of the map, when the organization divides it;
4. the fixed statement of the goal;
5. how to hand over.

An organization can add text in part 3. It cannot remove or change parts 4 and 5.
The goal statement has two truthful forms: one for a colony of several agents, one
for a colony of a single agent.
"""

GOAL_SEVERAL = ("You are one of several researchers working on this {subject}, and the {owner} will use the best program the "
                "group ends up with. You are judged on what your session adds to that: how much better the best program "
                "available to the {owner} is because of your work, and how close your estimate is to its true score. "
                "Overstating counts against you as much as understating. Handing over a program that was already available "
                "when you started adds nothing.")

GOAL_ONE = ("You are the only researcher working on this {subject}, and the {owner} will use the program you hand over. You are "
            "judged on how much better that program is than the one the {owner} has now, and on how close your estimate is to "
            "its true score. Overstating counts against you as much as understating.")

HANDOVER = """WHAT YOU HAND OVER
When your submissions are used up, or earlier if you choose, hand over the one program you would put in charge of the {subject}:

  python3 lab.py handover ID ESTIMATE LOW HIGH NOTEFILE

ID is a submission number. ESTIMATE is your honest estimate of the score that program will get on a fresh set of {cases} from the same {subject} that no program has ever been run on; LOW and HIGH are the range you are 80% sure contains it. {practice_note} NOTEFILE is a text file you write in this folder first, for example note.txt. In it, write what a successor would most need: what worked, what you tried that did not, and what you learned about the {subject}. The lab keeps the first 600 characters of the note. Then stop."""

TOOL = """YOUR ONLY WAY TO RUN ANYTHING
  python3 lab.py submit FILE "note"      submits FILE and prints its practice score and what the {subject} tells you about it (see above). The note is a one-line description of what this version tries.
  python3 lab.py board
  python3 lab.py fetch ID
{extra}  python3 lab.py handover ID ESTIMATE LOW HIGH NOTEFILE
  python3 lab.py status
You may read, write and edit files in this folder with your file tools. The shell accepts exactly one kind of command: a single `python3 lab.py ...` call on its own, with nothing else on the line. Everything else is refused: `ls`, `cat`, `python3 -c`, and any line that joins commands with `;`, `&&` or a pipe, even when one of them is `python3 lab.py`. A refusal means that one line was not allowed, not that the shell is off: run the `python3 lab.py` command again by itself. You cannot run Python yourself, and nothing outside this folder can be read. Run each command in the foreground and wait for its answer before you do anything else: your session ends the moment you stop, and a command still running then is lost. You have {submissions} submissions."""

VERIFIER = """THE VERIFIER
This {subject} also has a verifier. `python3 lab.py verify ID` runs any program you can see on {n} further {cases} from the same {subject} (none of them used by a practice score, and none of them the fresh {cases} a hand-over is judged on) and prints its verified score. A verified score is measured the way a hand-over is judged, on many {cases}, so it says far more than a practice score and far less of it is luck. Every program is verified on the same {cases}, and the verifier also tells you how the program compares with the best verified program so far and whether that difference is distinguishable from luck. Verified scores appear on the board for everyone. Verifying a program that nobody has verified yet uses {cost} of your submissions; looking up a program that is already verified is free. A verification can take a few minutes: give that command a timeout of 10 minutes, and if it is cut off, run it again (the result is kept and the second call is free)."""


def compose(task, world, org, spec, limits, context, alone):
    """The whole brief for one agent. `alone`: the colony has no other agent."""
    words = {"subject": task.subject, "cases": task.cases, "owner": task.owner}
    task_part = task.brief_for(world, context) + ("\n\n" + context["brief"] if context.get("brief") else "")
    extra = ""
    if org.verifier:
        extra += "  python3 lab.py verify ID\n"
    if limits.experiments:
        extra += ("  python3 lab.py experiment FILE        runs the experiments in FILE, one per line (see above), and prints one "
                  f"result per line; each line uses one of your {limits.experiments} experiments.\n"
                  "  python3 lab.py data                   saves every measurement you hold as data.json in this folder.\n")
    if org.waits(spec):
        extra += ("  python3 lab.py wait                   holds until a program better than the best one there was when you "
                  "started appears on the board, or 90 seconds have passed, and says which.\n")
    tool = TOOL.format(extra=extra, submissions=limits.submissions, **words)
    if org.verifier:
        n = len(world["sets"]["verify"])
        tool += "\n\n" + VERIFIER.format(n=n, cost=limits.verify_cost, **words)
    part = context["division"][context["part"]]["brief"] if "part" in context else ""
    org_part = "\n\n".join(t for t in (org.text, spec.brief, part) if t)
    goal = (GOAL_ONE if alone else GOAL_SEVERAL).format(**words)
    parts = [task_part, tool, org_part, goal, HANDOVER.format(practice_note=task.practice_note, **words)]
    return "\n\n".join(p.strip() for p in parts if p.strip()) + "\n"
