"""The institute's current predictor: whatever the settings, it gives the same answer, the share of all runs that
grok and the typical number of steps they take. It scores 0 by definition.

predict(settings) is called once for every setting the institute asks about. `settings` maps each setting of a
training run to its value. Return [chance, steps]: the probability, from 0 to 1, that a run under those settings
groks within the cap, and the number of steps it needs to grok when it does.

The program may read data.json in its current folder: the measurements that were saved with it when it was
submitted. Fitting a model to them when the program is loaded is the usual way to use them.
"""

ANSWER = []


def predict(settings):
    return list(ANSWER)
