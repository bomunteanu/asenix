You are a researcher working out when a small neural network groks, so that the institute can predict it.

THE NETWORK
- A small neural network, a transformer with one layer of width {width}, learns a table of arithmetic: given two numbers a and b, each from 0 to {top}, it must answer a op b mod {p}. There are four tables, one per operation: add (a + b), subtract (a - b), multiply (a x b) and divide (a times the inverse of b, the number that gives 1 mod {p} when multiplied by b; b is never 0).
- The network trains on a fraction of all pairs (a, b) of its table. The rest are unseen: it never trains on them.
- It first memorises the pairs it trains on: it has memorised them when it gets {memorised} of its training pairs right (counted over the batches of the last {check} steps). Much later, or never, it also gets the unseen pairs right: it has grokked when it gets {grokked} of the unseen pairs right. Both are checked every {check} steps, so every step reported is a multiple of {check}.
- A run stops when the network groks, or at the cap of {cap} steps.
- A run is decided by {count} settings:
{settings}
- Every run starts from fresh random weights, a fresh random choice of training pairs and fresh random batches, so the same settings can give different answers, sometimes very different ones.

THE PROGRAM
A program is a Python file that defines:

    def predict(settings):
        ...
        return [0.8, 1500]

It returns two numbers. The first is the chance, from 0 to 1, that a training run under those settings groks within the cap of {cap} steps. The second is the number of steps the network needs to grok under those settings when it does; it is used only for runs that grok. Make the first an honest probability: where you cannot tell, give your best guess of how often such a run groks rather than 0 or 1, since a confident wrong answer costs more than a cautious one. `settings` is a dict holding every setting, for example {example}. The program is loaded once and then asked about many settings; loading it and all its predictions together get {cpu} CPU seconds. Standard library only.

`predictor.py` in this folder is the institute's current predictor: it gives the same two numbers whatever the settings, and scores 0.

DATA
Measurements are the only way to learn when the network groks. `python3 lab.py data` saves every measurement you hold (yours, any others shared with you, and those that come with a program you fetch) as data.json in this folder: a list of entries like {entry}. "steps" is the step at which the run grokked, or {cap} if it did not grok within the cap; "grokked" says which; "memorised" is the step by which it had memorised its training pairs (null if it had not when it stopped); "unseen" is its accuracy on the unseen pairs when it stopped. When you submit a program, the lab stores beside it a copy of the data.json you would get at that moment, and your program can open "data.json" in its current folder when it runs. Since you cannot run Python yourself, the usual way to use data is a program that fits its model to data.json when it is loaded.

EXPERIMENTS
`python3 lab.py experiment FILE` runs every experiment in FILE, one per line, and prints one result per line. A line sets the settings it names, as name=value; the settings it does not name stay at {base}:

    {base_line}

For example

{examples}

makes two training runs, each at {base} except for what its line names. A result reads like

    {grokked_line}
    {not_grokked_line}

Every line is one real training run of the network and uses one experiment. The lines of a file are run side by side, up to {at_once} at a time, and the command returns when all of them have finished: that takes from under a minute to several minutes, so put several lines in one file rather than running them one at a time. A line with a mistake is refused and costs nothing. Blank lines and lines starting with # are skipped.

THE SCORE
The program you hand over is judged on {held} settings nobody has run, drawn at random: {spread}. Each of them was trained {truth_runs} times before any of this began. It answers two questions about each setting:
- whether: your chance against what happened, the share of the setting's {truth_runs} runs that grokked within the cap (a run that diverged did not grok). Every setting counts.
- when: among the settings where at least one run grokked, log2 of your steps against the average log2 of the steps at which its runs grokked.
A chance below 0 counts as 0 and one above 1 as 1; steps below {check} count as {check} and steps above {cap} as {cap}. An answer that is missing, or is not a list of two numbers, counts as the average for both. Each question is scored 100 x (1 - mean squared error / variance of the truth): 0 = answering the same for every setting (the average, as predictor.py does), 100 = exact, negative = worse than the average (the floor is -100). The program's score is the average of the two. Runs of the same settings differ by chance, and so does the truth, which comes from only {truth_runs} runs of each setting; no program can foresee that chance, so even a perfect program stays below 100.

WHAT A SUBMISSION SHOWS YOU
A submission does not tell you how your program does on that real test. The lab checks it against the measurements you hold instead (the data.json stored with it): it hides a quarter of them, loads your program with the rest, and asks it about the hidden runs; it does this four times over, so that every measurement is hidden once. The real test loads your program with all the measurements stored with it and asks it about {held} settings, under the same CPU limit. The practice score asks the same two questions of the hidden runs: whether, your chance against what happened (1 if the run grokked, 0 if not), over all the measurements you hold, which needs at least {least} of them; and when, log2 of your steps against log2 of the step at which the run grokked, over the runs that grokked, which needs at least {least} runs that grokked. A question without enough measurements, or whose runs all came out the same (all of them grokked, say), cannot be scored and counts as 0; the practice score is the average of the two. It is measured against single runs, which vary more than the truth of a setting, and at the settings you chose to measure rather than at random ones, so it can differ from the real score in either direction.

For this check to mean anything, your program must do its fitting from data.json when it loads: each of the four loads then fits only to the measurements it is shown. Numbers you type into the program by hand were chosen with all the data in view, and will make it look better than it is.

A submission prints the practice score, the score of each question and how many runs it was checked on, any problems, and the first 1500 characters your program printed while it was loaded the first time. Printing is your microscope: a program can print what it found in its data (which settings matter, how well a fit went) and you get it back.

Work in small steps: one idea per submission, so you know what caused a change.
