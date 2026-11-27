"""Pure functions for the predict task: the text, its split into training text and test stretches,
the owner's simple predictor, and the scale's reference. Standard library only.

A predictor is `predictor(train, alphabet)`, which returns `step`: `step(None)` gives the weights
for the first character of a stretch and `step(c)` the weights for the character after c.
"""
import lzma
import math
import random
from collections import Counter

BLOCK = 2000                     # characters in one stretch
STRETCHES = 10                   # stretches in the practice set, and again in the held set
FLOOR = 1e-6                     # the share of equal weights mixed into every prediction


def clean(raw):
    """Tabs become four spaces, carriage returns go, and any character other than a newline or
    printable ASCII (32 to 126) becomes '?'."""
    raw = raw.replace("\t", "    ").replace("\r", "")
    return "".join(c if c == "\n" or 32 <= ord(c) <= 126 else "?" for c in raw)


def split(text, seed, block=BLOCK, n=STRETCHES):
    """(training text, practice stretches, held stretches). The text is cut into consecutive pieces of
    `block` characters (the short remainder is dropped); a seeded shuffle picks n practice and n held
    pieces (each set in text order) and the rest, in order and joined, is the training text."""
    pieces = [text[i:i + block] for i in range(0, len(text) - block + 1, block)]
    if len(pieces) < 3 * n:
        raise ValueError(f"the text has {len(pieces)} pieces of {block} characters, fewer than {3 * n}")
    order = list(range(len(pieces)))
    random.Random(seed).shuffle(order)
    practice, held = sorted(order[:n]), sorted(order[n:2 * n])
    rest = set(order[2 * n:])
    train = "".join(p for i, p in enumerate(pieces) if i in rest)
    return train, [pieces[i] for i in practice], [pieces[i] for i in held]


def probability(weights, index):
    """The probability the lab takes from a list of weights for the character at `index`."""
    return (1 - FLOOR) * weights[index] / sum(weights) + FLOOR / len(weights)


def starting(train, alphabet):
    """The owner's simple predictor: counts of single characters, pairs and triples in the training
    text, each order smoothed towards the one below it. It does not learn from the test characters."""
    A, N = len(alphabet), len(train)
    one = Counter(train)
    two = Counter(zip(train, train[1:]))
    three = Counter(zip(train, train[1:], train[2:]))
    first = Counter(train[:-1])                          # a as the first character of a pair
    first2 = Counter(zip(train[:-2], train[1:-1]))       # ab as the first two characters of a triple
    p0 = [(one[c] + 1) / (N + A) for c in alphabet]

    def p1(a):
        return [(two[a, c] + 2 * p0[i]) / (first[a] + 2) for i, c in enumerate(alphabet)]

    def p2(a, b):
        q = p1(b)
        return [(three[a, b, c] + 2 * q[i]) / (first2[a, b] + 2) for i, c in enumerate(alphabet)]

    seen = []

    def step(c):
        if c is None:
            seen.clear()
            return p0
        seen.append(c)
        return p1(c) if len(seen) == 1 else p2(seen[-2], c)
    return step


def bits(step_factory, train, alphabet, stretches):
    """Average bits per character of a predictor on each stretch, computed the way the harness does."""
    index = {c: i for i, c in enumerate(alphabet)}
    step = step_factory(train, alphabet)
    out = []
    for s in stretches:
        w, total = step(None), 0.0
        for k, c in enumerate(s):
            total += -math.log2(probability(w, index[c]))
            if k < len(s) - 1:
                w = step(c)
        out.append(total / len(s))
    return out


def reference(train, stretches):
    """Bits per character that lzma (preset 9, extreme) needs for the stretches once it has the training text."""
    def size(t):
        return len(lzma.compress(t.encode(), preset=9 | lzma.PRESET_EXTREME))
    return (size(train + "".join(stretches)) - size(train)) * 8 / sum(map(len, stretches))
