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

WHAT A SUBMISSION SHOWS YOU
A submission runs your policy on {practice} practice episodes and prints its score, how much of the current policy's cost it saved in each episode, any problems, and whatever your program printed during the first practice episode (first 1500 characters). Each takes up to a minute.

Printing is your microscope: a submission can print statistics about what it sees (arrival gaps, family runs, how slack relates to weight) and you get the first 1500 characters back. That is the only way to learn the workshop's character.

Work in small steps: one idea per submission, so you know what caused a change.
