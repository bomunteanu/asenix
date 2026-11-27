"""What the owner has now: runs of growing length with alternating sign."""
N = 0


def construct():
    seq, run, sign = [], 1, 1        # one +1, two -1, three +1, four -1, ..., cut to length N
    while len(seq) < N:
        seq += [sign] * run
        run, sign = run + 1, -sign
    return seq[:N]
