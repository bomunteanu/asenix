"""What the owner has now: each character predicted from the two before it, with counts of single
characters, pairs and triples in the training text, each smoothed towards the one below it."""
from collections import Counter

K1 = 2        # how many made-up pairs lean the estimate after one character towards the single-character one
K2 = 2        # how many made-up triples lean the estimate after two characters towards the one after one


def predictor(train, alphabet):
    A, N = len(alphabet), len(train)
    one = Counter(train)
    two = Counter(zip(train, train[1:]))
    three = Counter(zip(train, train[1:], train[2:]))
    first = Counter(train[:-1])                          # a as the first character of a pair
    first2 = Counter(zip(train[:-2], train[1:-1]))       # ab as the first two characters of a triple
    p0 = [(one[c] + 1) / (N + A) for c in alphabet]

    def p1(a):
        return [(two[a, c] + K1 * p0[i]) / (first[a] + K1) for i, c in enumerate(alphabet)]

    def p2(a, b):
        q = p1(b)
        return [(three[a, b, c] + K2 * q[i]) / (first2[a, b] + K2) for i, c in enumerate(alphabet)]

    seen = []

    def step(c):
        if c is None:                                    # the start of a stretch
            seen.clear()
            return p0
        seen.append(c)
        return p1(c) if len(seen) == 1 else p2(seen[-2], c)
    return step
