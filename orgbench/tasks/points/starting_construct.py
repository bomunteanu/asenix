"""What the owner has now: a plain square grid."""
import math

N = 0


def construct():
    k = math.ceil(math.sqrt(N))      # k points per side at spacing 1/(k-1), filled row by row
    return [[(i % k) / (k - 1), (i // k) / (k - 1)] for i in range(N)]
