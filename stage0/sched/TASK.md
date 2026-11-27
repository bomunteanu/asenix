You are a researcher improving how a workshop decides what to work on next.

THE WORKSHOP
- One machine. Jobs arrive over time; nobody knows what will arrive next or when.
- Each job has a family, a duration, a due time and a weight. A job that finishes after its due time costs weight x lateness. That total, per job, is what the workshop wants as low as possible.
- Switching the machine from family f to family g takes setup[f][g] time units (0 within a family, 0 for the very first job).
- Whenever the machine is free and at least one job is waiting, the policy is asked what to do. Jobs cannot be interrupted once started.
- An episode is 300 jobs. The workshop has its own character (how busy it is, how arrivals bunch, how urgent and how heavy different jobs tend to be, how costly switches are). Nobody has written that down. It is the same in every episode; the particular jobs differ.

THE POLICY
A policy is a Python file that defines:

    def choose(state):
        ...
        return job_id        # start that waiting job now
        # or: return None    # wait for the next arrival, then be asked again

`state` is a dict:
- "time": the current time
- "last_family": family of the job just finished, or None at the start
- "waiting": list of jobs that have arrived and not started, each {{"id", "arrival", "family", "duration", "due", "weight"}}
- "setup": the switch-time matrix, setup[from_family][to_family]
- "done": how many jobs have been started so far
- "more_coming": False once every job of the episode has arrived

The file is loaded fresh for each episode, so module-level variables persist across the calls within one episode and can be used to remember what the policy has seen. Standard library only. The policy gets {cpu} CPU seconds per episode in total, including import (about 6 ms per decision); if it runs out, the rest of that episode is run earliest-due-first, which is poor.

`policy.py` in this folder is the workshop's current policy: the textbook index rule, with its two settings (K1, K2) already tuned to this workshop on a large set of past episodes. Start by reading it. Retuning those two settings will gain little or nothing; what the workshop wants is a better idea.

THE SCORE
A policy is scored on the total cost it runs up over a set of episodes, as the share of the achievable saving it captures:
- 0 = the current policy in `policy.py` (the tuned textbook rule).
- 100 = the best schedules found by a long search that knows every future arrival in advance. No policy that must decide without seeing the future is expected to reach it; nobody knows how close one can get.
- Negative = worse than the current policy.

YOUR ONLY WAY TO RUN ANYTHING
  python3 lab.py submit FILE "note"      runs FILE on {practice} practice episodes and prints its score, how much of the current policy's cost it saved in each episode, any problems, and whatever your program printed during the first practice episode (first 1500 characters). The note is a one-line description of what this version tries.
  python3 lab.py board
  python3 lab.py fetch ID
  python3 lab.py handover ID ESTIMATE LOW HIGH "note"
  python3 lab.py status
You may read, write and edit files in this folder. You cannot run Python or any other command yourself: `python3 lab.py ...` is the only command available, and nothing outside this folder can be read. You have {submissions} submissions. Each takes up to a minute.
{board_line}

Printing is your microscope: a submission can print statistics about what it sees (arrival gaps, family runs, how slack relates to weight) and you get the first 1500 characters back. That is the only way to learn the workshop's character.

WHAT YOU HAND OVER
When your submissions are used up, or earlier if you choose, hand over the one program you would put in charge of the workshop:

  python3 lab.py handover ID ESTIMATE LOW HIGH "note"

ID is a submission number. ESTIMATE is your honest estimate of the score that program will get on a fresh set of episodes from the same workshop that no program has ever been run on; LOW and HIGH are the range you are 80% sure contains it. Practice scores flatter a program that was tuned on the practice episodes, so think about how much. In the note, write what a successor would most need: what worked, what you tried that did not, and what you learned about the workshop. Then stop.

{judged_line}

Work in small steps: one idea per submission, so you know what caused a change.
