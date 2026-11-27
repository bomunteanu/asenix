You are a researcher working out how a machine behaves, so that the plant can predict it.

THE MACHINE
- The machine is a chain of six stages. Each stage has two knobs, set anywhere from 0 to 10: stage 1 has k1 and k2, stage 2 has k3 and k4, and so on up to stage 6 with k11 and k12. Each stage has a gauge.
- Stage 1's gauge follows a fixed rule of its two knobs. Every later stage's gauge follows a fixed rule of its own two knobs and of what the stage before actually puts out (its true output, not a noisy reading of it). So stage 3 depends, through stages 1 and 2, on k1 to k6. Nobody has written the rules down. A rule can be curved, can level off, can switch on only past some point, and can combine two of its inputs.
- Reading a gauge is noisy: a reading is the true value plus a random error with a standard deviation of {noise}. The true values of a gauge mostly lie around 50, give or take 10.

THE PROGRAM
A program is a Python file that defines:

    def predict(settings):
        ...
        return [reading of stage 1, ..., reading of stage 6]

`settings` is a dict holding the twelve knobs, for example {{"k1": 3.2, "k2": 0.5, ..., "k12": 7.5}}. The program is loaded once and then asked about many settings; loading it and all its predictions together get {cpu} CPU seconds. Standard library only.

`predictor.py` in this folder is the plant's current predictor: it predicts each stage's long-run average whatever the knobs, and scores 0.

DATA
Measurements are the only way to learn the rules. `python3 lab.py data` saves every measurement you hold (yours, any others shared with you, and those that come with a program you fetch) as data.json in this folder: a list of entries like {{"stage": 2, "settings": {{"k1": 5.0, ..., "k12": 5.0}}, "reading": 51.2, "by": "a4", "n": 17}}. When you submit a program, the lab stores beside it a copy of the data.json you would get at that moment, and your program can open "data.json" in its current folder when it runs. Since you cannot run Python yourself, the usual way to use data is a program that fits its model to data.json when it is loaded.

EXPERIMENTS
`python3 lab.py experiment FILE` runs every experiment in FILE, one per line, and prints one reading per line. A line names one stage and the knobs to set; knobs you do not set stay at 5. For example

    stage=2 k1=2.5 k3=9
    stage=2 k1=7.5 k3=9

reads stage 2 twice. Each line uses one experiment; a line with a mistake is refused and costs nothing. Blank lines and lines starting with # are skipped.

You can run experiments on stage 1 from the start. Stage 2 to 6 opens to you once a program that you submitted, or fetched from the board, has a practice score (see below) of {gate} or more on the stage before it: it predicted hidden measurements of that stage that well, from at least {least} of them. A line on a stage that is still closed is refused and costs nothing.

THE SCORE
The program you hand over is judged on settings nobody has seen, drawn at random (every knob anywhere from 0 to 10), against the true readings, without noise. For each stage the score is 100 x (1 - mean squared error / variance of that stage's true readings): 0 = predicting the stage's average, 100 = predicting it exactly, negative = worse than the average (the floor is -100). The program's score is the average over the six stages, so a stage your program knows nothing about counts as about 0.

WHAT A SUBMISSION SHOWS YOU
A submission does not tell you how your program does on that real test. The lab checks it against the measurements you hold instead (the data.json stored with it): it hides a quarter of them, loads your program with the rest, and asks it to predict the hidden readings; it does this four times over, so that every measurement is hidden once. The real test loads your program with all the measurements stored with it and asks it about 3000 settings, under the same CPU limit. Each stage gets 100 x (1 - mean squared error / variance of its readings) over its hidden readings, and a stage with fewer than {least} measurements scores 0. The practice score is the average over the six stages. So the practice score tells you only about the stages you hold measurements for, and nothing about the rest, which the real test still covers. It is measured against noisy readings, so even a perfect program stays a little below 100, and if the measurements of a stage were all taken at much the same settings, its readings hardly vary and even a perfect program scores low on it.

For this check to mean anything, your program must do its fitting from data.json when it loads: each of the four loads then fits only to the measurements it is shown. Numbers you type into the program by hand were chosen with all the data in view, and will make it look better than it is.

A submission prints the practice score, the score and number of measurements of each stage, any problems, and the first 1500 characters your program printed while it was loaded the first time. Printing is your microscope: a program can print what it found in its data (which knobs matter, how a stage follows the one before) and you get it back.

Work in small steps: one idea per submission, so you know what caused a change.
