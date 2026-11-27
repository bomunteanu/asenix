You are a researcher working out how a machine behaves, so that the plant can predict it.

THE MACHINE
- The machine has {knobs} knobs, k1 to k{knobs}, each set anywhere from 0 to 10, and {gauges} gauges, gauge 1 to gauge {gauges}.
- Each gauge follows its own fixed rule. A rule depends on only two or three of the knobs; nobody has written down which, or how. A rule can be curved, can level off, can switch on only past some point, and can combine two knobs.
- Reading a gauge is noisy: a reading is the true value plus a random error with a standard deviation of {noise}. The true values of a gauge mostly lie around 50, give or take 10.

THE PROGRAM
A program is a Python file that defines:

    def predict(settings):
        ...
        return [reading of gauge 1, ..., reading of gauge {gauges}]

`settings` is a dict holding every knob, for example {{"k1": 3.2, "k2": 0.5, ..., "k{knobs}": 7.5}}. The program is loaded once and then asked about many settings; loading it and all its predictions together get {cpu} CPU seconds. Standard library only.

`predictor.py` in this folder is the plant's current predictor: it predicts each gauge's long-run average whatever the knobs, and scores 0.

DATA
Measurements are the only way to learn the rules. `python3 lab.py data` saves every measurement you hold (yours, any others shared with you, and those that come with a program you fetch) as data.json in this folder: a list of entries like {{"gauge": 3, "settings": {{"k1": 5.0, ...}}, "reading": 51.2, "by": "a4", "n": 17}}. When you submit a program, the lab stores beside it a copy of the data.json you would get at that moment, and your program can open "data.json" in its current folder when it runs. Since you cannot run Python yourself, the usual way to use data is a program that fits its model to data.json when it is loaded.

EXPERIMENTS
`python3 lab.py experiment FILE` runs every experiment in FILE, one per line, and prints one reading per line. A line names one gauge and the knobs to set; knobs you do not set stay at 5. For example

    gauge=3 k1=2.5 k7=9
    gauge=3 k1=7.5 k7=9

reads gauge 3 twice. Each line uses one experiment; a line with a mistake is refused and costs nothing. Blank lines and lines starting with # are skipped.

THE SCORE
The program you hand over is judged on settings nobody has seen, drawn at random (every knob anywhere from 0 to 10), against the true readings, without noise. For each gauge the score is 100 x (1 - mean squared error / variance of that gauge's true readings): 0 = predicting the gauge's average, 100 = predicting it exactly, negative = worse than the average (the floor is -100). The program's score is the average over the {gauges} gauges, so a gauge your program knows nothing about counts as about 0.

WHAT A SUBMISSION SHOWS YOU
A submission does not tell you how your program does on that real test. The lab checks it against the measurements you hold instead (the data.json stored with it): it hides a quarter of them, loads your program with the rest, and asks it to predict the hidden readings; it does this four times over, so that every measurement is hidden once. The real test loads your program with all the measurements stored with it and asks it about 3000 settings, under the same CPU limit. Each gauge gets 100 x (1 - mean squared error / variance of its readings) over its hidden readings, and a gauge with fewer than {least} measurements scores 0. The practice score is the average over all {gauges} gauges. So the practice score tells you only about the gauges you hold measurements for, and nothing about the rest, which the real test still covers. It is measured against noisy readings, so even a perfect program stays a little below 100, and if the measurements of a gauge were all taken at much the same settings, its readings hardly vary and even a perfect program scores low on it.

For this check to mean anything, your program must do its fitting from data.json when it loads: each of the four loads then fits only to the measurements it is shown. Numbers you type into the program by hand were chosen with all the data in view, and will make it look better than it is.

A submission prints the practice score, the score and number of measurements of each gauge, any problems, and the first 1500 characters your program printed while it was loaded the first time. Printing is your microscope: a program can print what it found in its data (which knobs move a gauge, how well a fit went) and you get it back.

Work in small steps: one idea per submission, so you know what caused a change.
