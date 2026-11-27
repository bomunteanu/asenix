"""Pure functions on arrangements of points in the unit square. Standard library only.

An arrangement is a list of [x, y] pairs. The host uses these on whatever a program
returned; nothing computed inside the sandbox is trusted.
"""
import math


def grid(n):
    """The starting arrangement: k = ceil(sqrt(n)) points per side at spacing 1/(k-1), the first n row by row."""
    k = math.ceil(math.sqrt(n))
    return [[(i % k) / (k - 1), (i // k) / (k - 1)] for i in range(n)]


def validate(obj, n):
    """The returned object as n pairs of floats, or None and why not. A pair is a list of two
    finite real numbers; bools are not numbers. Coordinates are not yet clamped."""
    if not isinstance(obj, list):
        return None, f"returned {_kind(obj)}, not a list of {n} pairs"
    if len(obj) != n:
        return None, f"returned {len(obj)} items, not {n}"
    points = []
    for i, p in enumerate(obj):
        if not isinstance(p, list) or len(p) != 2:
            return None, f"item {i} is {_kind(p)}, not a pair [x, y]"
        for v in p:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return None, f"item {i} has a coordinate that is {_kind(v)}, not a number"
            if isinstance(v, float) and not math.isfinite(v):
                return None, f"item {i} has a coordinate that is not finite ({v})"
        points.append([_number(p[0]), _number(p[1])])
    return points, None


def clamp(points):
    """Every coordinate moved into [0, 1]: (clamped arrangement, how many coordinates were moved)."""
    moved, out = 0, []
    for x, y in points:
        cx, cy = min(1.0, max(0.0, x)), min(1.0, max(0.0, y))
        moved += (cx != x) + (cy != y)
        out.append([cx, cy])
    return out, moved


def smallest(points):
    """The smallest distance between two points and the pair (i, j), i < j, where it lies (the first such pair)."""
    best, pair = math.inf, None
    for i in range(len(points)):
        xi, yi = points[i]
        for j in range(i + 1, len(points)):
            d = math.hypot(xi - points[j][0], yi - points[j][1])
            if d < best:
                best, pair = d, (i, j)
    return best, pair


def signature(points, m):
    """A short name for an arrangement, the same for its mirror images, rotations and reorderings:
    its smallest distance, how many pairs are within 0.1% of it, and how many points touch an edge."""
    close = sum(math.hypot(points[i][0] - points[j][0], points[i][1] - points[j][1]) < m * (1 + 1e-3)
                for i in range(len(points)) for j in range(i + 1, len(points)))
    edge = sum(min(x, y, 1 - x, 1 - y) <= 1e-6 for x, y in points)
    return f"{m:.5f}/{close}/{edge}"


def _number(v):
    """A coordinate as a float. It is first bounded to [-1, 2], which changes nothing once it is clamped
    into [0, 1] and lets an integer of any size become a float."""
    return float(min(max(v, -1), 2))


def _kind(v):
    if v is None:
        return "None"
    if isinstance(v, bool):
        return f"a bool ({v})"
    if isinstance(v, (list, dict, str)):
        return f"a {type(v).__name__} of length {len(v)}"
    return f"a {type(v).__name__}"
