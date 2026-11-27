"""The plant's current predictor: whatever the settings, it predicts each gauge's long-run
average reading. It scores 0 by definition.

predict(settings) is called once for every setting the plant asks about. `settings` maps
each knob (and site condition, where there are any) to its value. Return a list with one
predicted reading per gauge, in gauge order.

The program may read data.json in its current folder: the measurements that were saved with
it when it was submitted. Fitting a model to them when the program is loaded is the usual
way to use them.
"""

MEANS = []


def predict(settings):
    return list(MEANS)
