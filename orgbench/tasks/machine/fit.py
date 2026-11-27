"""A generic fitter, standing for what a competent effort can reach: find the few inputs
that matter, then least squares on a small basis of them and their pairwise products.

Pure Python and self-contained (it imports only math), because the scripted stand-in
agents paste this file into the programs they submit, which fit at import inside the
sandbox. Calibration uses it on the host.

    model = fit(rows, readings, names)    # rows: dicts of inputs (values about 0 to 10)
    y = apply(model, row)
"""
import math

BASES = ("mean", "linear", "small", "full")


def features(x, names, kind):
    """The basis of one row: a constant, then per input and per pair of inputs."""
    v = [x[n] / 10.0 for n in names]
    row = [1.0]
    if kind == "mean":
        return row
    row += v
    if kind == "linear":
        return row
    row += [a * a for a in v] + [a * a * a for a in v]
    if kind == "full":
        row += [math.exp(-5.0 * a) for a in v] + [math.sqrt(max(a, 0.0) + 0.01) for a in v]
    for i in range(len(v)):
        for j in range(i + 1, len(v)):
            row.append(v[i] * v[j])
            if kind == "full":
                row += [v[i] * v[i] * v[j], v[i] * v[j] * v[j]]
    return row


def solve(rows, ys, ridge=1e-4):
    """Least squares with a little ridge, by the normal equations and Gaussian elimination."""
    m = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(m)] for i in range(m)]
    b = [sum(r[i] * y for r, y in zip(rows, ys)) for i in range(m)]
    for i in range(1, m):                       # the constant goes unpenalised
        a[i][i] += ridge * len(rows)
    for col in range(m):
        piv = max(range(col, m), key=lambda r: abs(a[r][col]))
        a[col], a[piv], b[col], b[piv] = a[piv], a[col], b[piv], b[col]
        if abs(a[col][col]) < 1e-12:
            continue
        for r in range(col + 1, m):
            f = a[r][col] / a[col][col]
            if f:
                for c in range(col, m):
                    a[r][c] -= f * a[col][c]
                b[r] -= f * b[col]
    coef = [0.0] * m
    for i in range(m - 1, -1, -1):
        if abs(a[i][i]) >= 1e-12:
            coef[i] = (b[i] - sum(a[i][c] * coef[c] for c in range(i + 1, m))) / a[i][i]
    return coef


def _sse(xs, ys, names, kind):
    rows = [features(x, names, kind) for x in xs]
    coef = solve(rows, ys)
    return sum((sum(c * f for c, f in zip(coef, r)) - y) ** 2 for r, y in zip(rows, ys))


def _cv_error(xs, ys, names, kind, folds=5):
    """Mean squared error of the basis on held-out folds."""
    err, n = 0.0, len(xs)
    for k in range(folds):
        train = [i for i in range(n) if i % folds != k]
        test = [i for i in range(n) if i % folds == k]
        if not test or len(train) <= len(features(xs[0], names, kind)):
            return float("inf")
        coef = solve([features(xs[i], names, kind) for i in train], [ys[i] for i in train])
        err += sum((sum(c * f for c, f in zip(coef, features(xs[i], names, kind))) - ys[i]) ** 2 for i in test)
    return err / n


def fit(xs, ys, names, max_inputs=3):
    """Choose up to `max_inputs` inputs by forward selection, then the basis with the lowest
    cross-validated error, and fit it on all the data. An input is added when it explains at
    least a tenth of what is left; when no single one does, a pair may (an effect that only
    shows in an interaction)."""
    chosen, best = [], sum((y - sum(ys) / len(ys)) ** 2 for y in ys) if ys else 0.0
    while len(chosen) < max_inputs and len(xs) > 4 * (len(chosen) + 2):
        rest = [n for n in names if n not in chosen]
        trial = {(n,): _sse(xs, ys, chosen + [n], "small") for n in rest}
        if trial and min(trial.values()) > 0.9 * best and len(chosen) + 2 <= max_inputs:
            trial = {(a, b): _sse(xs, ys, chosen + [a, b], "small") for i, a in enumerate(rest) for b in rest[i + 1:]}
        if not trial or min(trial.values()) > 0.9 * best:
            break
        add = min(trial, key=trial.get)
        chosen += list(add)
        best = trial[add]
    if not xs:
        return {"inputs": [], "kind": "mean", "coef": [50.0]}
    kind = min(BASES, key=lambda k: _cv_error(xs, ys, chosen, k)) if len(xs) >= 10 else "mean"
    return {"inputs": chosen, "kind": kind, "coef": solve([features(x, chosen, kind) for x in xs], ys)}


def apply(model, x):
    return sum(c * f for c, f in zip(model["coef"], features(x, model["inputs"], model["kind"])))
