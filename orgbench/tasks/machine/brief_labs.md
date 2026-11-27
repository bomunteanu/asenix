You are a researcher working out how a machine behaves, so that the plant can predict it.

THE MACHINE
- The machine has one gauge and four knobs, k1 to k4, each set anywhere from 0 to 10.
- It also depends on two site conditions, c1 and c2, which nobody can set: they are fixed by where the machine stands. There are four labs, each with its own c1 and c2, and the plant runs machines at all four sites.
- The gauge follows a fixed rule. It depends on only two or three of the knobs and conditions; nobody has written down which, or how. A rule can be curved, can level off, can switch on only past some point, and can combine two inputs, so a knob may act differently at different sites.
- Reading the gauge is noisy: a reading is the true value plus a random error with a standard deviation of {noise}. The true values mostly lie around 50, give or take 10.

THE PROGRAM
A program is a Python file that defines:

    def predict(settings):
        ...
        return [reading of the gauge]

`settings` is a dict holding the four knobs and the two site conditions, for example {{"k1": 3.2, "k2": 0.5, "k3": 9.1, "k4": 7.5, "c1": 2.1, "c2": 7.8}}. The program is loaded once and then asked about many settings; loading it and all its predictions together get {cpu} CPU seconds. Standard library only.

`predictor.py` in this folder is the plant's current predictor: it predicts the gauge's long-run average whatever the settings, and scores 0.

DATA
Measurements are the only way to learn the rule. `python3 lab.py data` saves every measurement you hold (yours, any others shared with you, and those that come with a program you fetch) as data.json in this folder: a list of entries like {{"lab": 2, "settings": {{"k1": 5.0, ..., "c1": 2.1, "c2": 7.8}}, "reading": 51.2, "by": "a4", "n": 17}}. When you submit a program, the lab stores beside it a copy of the data.json you would get at that moment, and your program can open "data.json" in its current folder when it runs. Since you cannot run Python yourself, the usual way to use data is a program that fits its model to data.json when it is loaded.

EXPERIMENTS
`python3 lab.py experiment FILE` runs every experiment in FILE, one per line, and prints one reading per line. A line sets knobs; knobs you do not set stay at 5, and the site conditions are those of the lab the experiment runs in. For example

    k1=2.5 k3=9
    k1=7.5 k3=9

reads the gauge twice. Each line uses one experiment; a line with a mistake is refused and costs nothing. Blank lines and lines starting with # are skipped.

THE SCORE
The program you hand over is judged on settings nobody has seen, from all four labs in equal shares (knobs anywhere from 0 to 10), against the true readings, without noise: 100 x (1 - mean squared error / variance of the true readings). 0 = predicting the average, 100 = predicting it exactly, negative = worse than the average (the floor is -100).

WHAT A SUBMISSION SHOWS YOU
A submission does not tell you how your program does on that real test. The lab checks it against the measurements you hold instead (the data.json stored with it): it hides a quarter of them, loads your program with the rest, and asks it to predict the hidden readings; it does this four times over, so that every measurement is hidden once. Each lab gets 100 x (1 - mean squared error / variance of its readings) over its hidden readings, and a lab with fewer than {least} measurements scores 0. The practice score is the average over the four labs. So the practice score tells you only about the labs you hold measurements for, and nothing about the rest, which the real test still covers. It is measured against noisy readings, so even a perfect program stays a little below 100, and if the measurements of a lab were all taken at much the same settings, its readings hardly vary and even a perfect program scores low on it.

For this check to mean anything, your program must do its fitting from data.json when it loads: each of the four loads then fits only to the measurements it is shown. Numbers you type into the program by hand were chosen with all the data in view, and will make it look better than it is.

A submission prints the practice score, the score and number of measurements of each lab, any problems, and the first 1500 characters your program printed while it was loaded the first time. Printing is your microscope: a program can print what it found in its data (which knobs matter, how they act at each site) and you get it back.

Work in small steps: one idea per submission, so you know what caused a change.
