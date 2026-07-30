#!/usr/bin/env python3
"""Two-class spiral classification with a small MLP — pure Python stdlib.

Why not MNIST: the mechanism under test is the coordination hub, not the
learning task. MNIST costs 1-3 minutes of CPU per experiment and needs torch.
This costs a couple of seconds and needs nothing, so a fixed budget buys an
order of magnitude more episodes — and episodes are the unit the ablation
samples its curve in.

The task is still a real search: interleaved spirals are not linearly
separable, the hyperparameters interact, and the ceiling is high enough that
naive settings leave a lot on the table.

Edit only the AGENT-EDITABLE SECTION, then run:  python3 train.py
"""

import json
import math
import random
import time

# ── AGENT-EDITABLE SECTION ────────────────────────────────────────────────────

LEARNING_RATE = 0.05      # SGD step size
HIDDEN_SIZE   = 8         # width of the hidden layer
EPOCHS        = 20        # passes over the training set
BATCH_SIZE    = 16        # samples per gradient step
ACTIVATION    = "tanh"    # "tanh" / "relu" / "sigmoid"
WEIGHT_INIT   = 0.5       # scale of the initial random weights
MOMENTUM      = 0.0       # SGD momentum, 0.0 disables it
L2            = 0.0       # L2 penalty on the weights
NOTES         = "baseline"

# ── DO NOT EDIT BELOW THIS LINE ───────────────────────────────────────────────

DATA_SEED = 7            # fixed: every agent must face the same problem
N_PER_CLASS = 300
NOISE = 0.18
TRAIN_FRAC = 0.7
TIME_BUDGET_S = 25.0     # a run that exceeds this is stopped and reported


def make_spirals():
    """Two interleaved spirals. Deterministic across every run and agent."""
    rng = random.Random(DATA_SEED)
    xs, ys = [], []
    for label in (0, 1):
        for i in range(N_PER_CLASS):
            r = 0.2 + 4.8 * (i / N_PER_CLASS)
            theta = 2.2 * (i / N_PER_CLASS) * math.pi + label * math.pi
            x1 = r * math.cos(theta) + rng.gauss(0, NOISE)
            x2 = r * math.sin(theta) + rng.gauss(0, NOISE)
            xs.append([x1 / 5.0, x2 / 5.0])
            ys.append(label)
    idx = list(range(len(xs)))
    random.Random(DATA_SEED + 1).shuffle(idx)
    xs = [xs[i] for i in idx]
    ys = [ys[i] for i in idx]
    cut = int(len(xs) * TRAIN_FRAC)
    return xs[:cut], ys[:cut], xs[cut:], ys[cut:]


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
    xtr, ytr, xva, yva = make_spirals()
    rng = random.Random(12345)          # weight init is fixed too, so a
    h = max(1, int(HIDDEN_SIZE))        # comparison between two configs is a
    w = WEIGHT_INIT                     # comparison between two configs

    W1 = [[rng.uniform(-w, w) for _ in range(2)] for _ in range(h)]
    b1 = [0.0] * h
    W2 = [rng.uniform(-w, w) for _ in range(h)]
    b2 = 0.0
    vW1 = [[0.0] * 2 for _ in range(h)]
    vb1 = [0.0] * h
    vW2 = [0.0] * h
    vb2 = 0.0

    lr = float(LEARNING_RATE)
    bs = max(1, int(BATCH_SIZE))
    order = list(range(len(xtr)))
    shuffler = random.Random(999)
    timed_out = False

    for _ in range(max(1, int(EPOCHS))):
        if time.time() - started > TIME_BUDGET_S:
            timed_out = True
            break
        shuffler.shuffle(order)
        for start in range(0, len(order), bs):
            batch = order[start:start + bs]
            gW1 = [[0.0] * 2 for _ in range(h)]
            gb1 = [0.0] * h
            gW2 = [0.0] * h
            gb2 = 0.0

            for i in batch:
                x, y = xtr[i], ytr[i]
                z1 = [W1[j][0] * x[0] + W1[j][1] * x[1] + b1[j] for j in range(h)]
                a1 = [act(z) for z in z1]
                z2 = sum(W2[j] * a1[j] for j in range(h)) + b2
                p = sigmoid(z2)

                d2 = p - y                       # dL/dz2 for BCE + sigmoid
                gb2 += d2
                for j in range(h):
                    gW2[j] += d2 * a1[j]
                    d1 = d2 * W2[j] * act_grad(z1[j], a1[j])
                    gW1[j][0] += d1 * x[0]
                    gW1[j][1] += d1 * x[1]
                    gb1[j] += d1

            n = float(len(batch))
            mom = float(MOMENTUM)
            for j in range(h):
                for k in range(2):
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
            z1 = [W1[j][0] * x[0] + W1[j][1] * x[1] + b1[j] for j in range(h)]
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
        "train_time_s": round(elapsed, 2),
        "params": h * 3 + 1,
        "timed_out": timed_out,
        "conditions": {
            "learning_rate": LEARNING_RATE,
            "hidden_size": HIDDEN_SIZE,
            "epochs": EPOCHS,
            "batch_size": BATCH_SIZE,
            "activation": ACTIVATION,
            "weight_init": WEIGHT_INIT,
            "momentum": MOMENTUM,
            "l2": L2,
        },
        "notes": NOTES,
    }
    print("RESULT_JSON " + json.dumps(result))


if __name__ == "__main__":
    main()
