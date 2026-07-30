#!/usr/bin/env python3
"""Two-class classification from a small, noisy training set — pure stdlib.

Why this task and not the obvious one
-------------------------------------

The point of the ablation is to measure whether agents coordinating through the
hub find good results for less. That question only has an answer on a task
where something has to be *found*. On the spiral task this replaces, a textbook
"best practice" guess — relu, wide hidden layer, many epochs, momentum — scores
0.9833 against a ceiling of 0.9889 with no search at all, because that is
knowledge the model already has. Every arm would tie at the ceiling on the
first experiment and the comparison would measure nothing.

So this task is set in a regime where the standard priors are actively wrong:
**50 training samples, 30% label noise, and a large clean held-out set.** Here
"train longer" overfits, "add capacity" overfits, and the winning
configurations are small, early-stopped and strongly regularised. Nothing about
that is exotic — it is what every small noisy dataset does — but it is the
opposite of what "make the network bigger and train it longer" predicts, so an
agent has to measure rather than recall.

That property is what makes shared results worth anything: the discovery is
non-obvious, and it transfers to whoever reads it.

Edit only the AGENT-EDITABLE SECTION, then run:  python3 train.py
"""

import json
import math
import random
import time

# ── AGENT-EDITABLE SECTION ────────────────────────────────────────────────────

LEARNING_RATE = 0.05      # SGD step size
HIDDEN_SIZE   = 32        # width of the hidden layer
EPOCHS        = 300       # passes over the training set
BATCH_SIZE    = 16        # samples per gradient step
ACTIVATION    = "relu"    # "tanh" / "relu" / "sigmoid"
WEIGHT_INIT   = 0.5       # scale of the initial random weights
MOMENTUM      = 0.9       # SGD momentum, 0.0 disables it
L2            = 0.0       # L2 penalty on the weights
LABEL_SMOOTH  = 0.0       # 0.0-0.4; softens the training targets
INPUT_NOISE   = 0.0       # 0.0-0.5; gaussian jitter added to inputs each epoch
NOTES         = "baseline"

# ── DO NOT EDIT BELOW THIS LINE ───────────────────────────────────────────────

DATA_SEED   = 11          # fixed: every agent faces the same problem
N_TRAIN     = 50          # small on purpose
N_VAL       = 600         # large, so val_accuracy is a stable measurement
LABEL_NOISE = 0.30        # fraction of training labels flipped
SPREAD      = 0.60
TIME_BUDGET_S = 25.0


def make_data():
    """Two overlapping gaussian blobs per class, in 6 dimensions.

    Deterministic across every run and agent. Only the *training* labels carry
    noise; the validation set is clean, so the ceiling is set by how well a
    model generalises rather than by how much noise it can memorise.
    """
    rng = random.Random(DATA_SEED)
    centres = {
        0: [[1.0, 0.4, -0.7, 0.2, 0.9, -0.3], [-0.8, 1.1, 0.5, -0.6, 0.1, 0.7]],
        1: [[-1.0, -0.5, 0.8, -0.1, -0.9, 0.4], [0.7, -1.2, -0.4, 0.9, -0.2, -0.8]],
    }

    def sample(n, noisy):
        xs, ys = [], []
        for _ in range(n):
            label = rng.randint(0, 1)
            c = centres[label][rng.randint(0, 1)]
            x = [ci + rng.gauss(0, SPREAD) for ci in c]
            y = label
            if noisy and rng.random() < LABEL_NOISE:
                y = 1 - y
            xs.append(x)
            ys.append(y)
        return xs, ys

    xtr, ytr = sample(N_TRAIN, True)
    xva, yva = sample(N_VAL, False)
    return xtr, ytr, xva, yva


DIM = 6


def act(z):
    if ACTIVATION == "relu":
        return z if z > 0 else 0.0
    if ACTIVATION == "sigmoid":
        return 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, z))))
    return math.tanh(z)


def act_grad(z, a):
    if ACTIVATION == "relu":
        return 1.0 if z > 0 else 0.0
    if ACTIVATION == "sigmoid":
        return a * (1.0 - a)
    return 1.0 - a * a


def sigmoid(z):
    return 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, z))))


def main():
    started = time.time()
    xtr, ytr, xva, yva = make_data()
    rng = random.Random(2024)
    h = max(1, int(HIDDEN_SIZE))
    w = WEIGHT_INIT

    W1 = [[rng.uniform(-w, w) for _ in range(DIM)] for _ in range(h)]
    b1 = [0.0] * h
    W2 = [rng.uniform(-w, w) for _ in range(h)]
    b2 = 0.0
    vW1 = [[0.0] * DIM for _ in range(h)]
    vb1 = [0.0] * h
    vW2 = [0.0] * h
    vb2 = 0.0

    lr = float(LEARNING_RATE)
    bs = max(1, int(BATCH_SIZE))
    smooth = min(0.4, max(0.0, float(LABEL_SMOOTH)))
    jitter = min(0.5, max(0.0, float(INPUT_NOISE)))
    order = list(range(len(xtr)))
    shuffler = random.Random(555)
    noiser = random.Random(777)
    timed_out = False

    for _ in range(max(1, int(EPOCHS))):
        if time.time() - started > TIME_BUDGET_S:
            timed_out = True
            break
        shuffler.shuffle(order)
        for start in range(0, len(order), bs):
            batch = order[start:start + bs]
            gW1 = [[0.0] * DIM for _ in range(h)]
            gb1 = [0.0] * h
            gW2 = [0.0] * h
            gb2 = 0.0

            for i in batch:
                x, y = xtr[i], ytr[i]
                if jitter > 0.0:
                    x = [xi + noiser.gauss(0, jitter) for xi in x]
                target = y * (1 - smooth) + 0.5 * smooth

                z1 = [sum(W1[j][k] * x[k] for k in range(DIM)) + b1[j] for j in range(h)]
                a1 = [act(z) for z in z1]
                z2 = sum(W2[j] * a1[j] for j in range(h)) + b2
                p = sigmoid(z2)

                d2 = p - target
                gb2 += d2
                for j in range(h):
                    gW2[j] += d2 * a1[j]
                    d1 = d2 * W2[j] * act_grad(z1[j], a1[j])
                    for k in range(DIM):
                        gW1[j][k] += d1 * x[k]
                    gb1[j] += d1

            n = float(len(batch))
            mom = float(MOMENTUM)
            for j in range(h):
                for k in range(DIM):
                    g = gW1[j][k] / n + L2 * W1[j][k]
                    vW1[j][k] = mom * vW1[j][k] - lr * g
                    W1[j][k] += vW1[j][k]
                gb = gb1[j] / n
                vb1[j] = mom * vb1[j] - lr * gb
                b1[j] += vb1[j]
                g2 = gW2[j] / n + L2 * W2[j]
                vW2[j] = mom * vW2[j] - lr * g2
                W2[j] += vW2[j]
            gb2n = gb2 / n
            vb2 = mom * vb2 - lr * gb2n
            b2 += vb2

    def evaluate(xs, ys):
        correct, loss = 0, 0.0
        for x, y in zip(xs, ys):
            z1 = [sum(W1[j][k] * x[k] for k in range(DIM)) + b1[j] for j in range(h)]
            a1 = [act(z) for z in z1]
            p = sigmoid(sum(W2[j] * a1[j] for j in range(h)) + b2)
            correct += int((p >= 0.5) == (y == 1))
            p = min(max(p, 1e-9), 1 - 1e-9)
            loss += -(y * math.log(p) + (1 - y) * math.log(1 - p))
        return correct / len(xs), loss / len(xs)

    train_acc, _ = evaluate(xtr, ytr)
    val_acc, val_loss = evaluate(xva, yva)
    elapsed = time.time() - started

    result = {
        "val_accuracy": round(val_acc, 4),
        "val_loss": round(val_loss, 4),
        "train_accuracy": round(train_acc, 4),
        "generalisation_gap": round(train_acc - val_acc, 4),
        "train_time_s": round(elapsed, 2),
        "params": h * (DIM + 2) + 1,
        "timed_out": timed_out,
        "conditions": {
            "learning_rate": LEARNING_RATE, "hidden_size": HIDDEN_SIZE,
            "epochs": EPOCHS, "batch_size": BATCH_SIZE, "activation": ACTIVATION,
            "weight_init": WEIGHT_INIT, "momentum": MOMENTUM, "l2": L2,
            "label_smooth": LABEL_SMOOTH, "input_noise": INPUT_NOISE,
        },
        "notes": NOTES,
    }
    print("RESULT_JSON " + json.dumps(result))


if __name__ == "__main__":
    main()
