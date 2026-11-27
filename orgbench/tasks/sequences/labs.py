"""Pure functions on binary sequences (the low-autocorrelation problem). Standard library only.

A sequence is a list of n values, each 1 or -1. The host uses these on whatever a program
returned; nothing computed inside the sandbox is trusted.
"""
import hashlib
import operator


def energy(seq):
    """E = C_1^2 + ... + C_{n-1}^2, where C_k = s[0]*s[k] + s[1]*s[k+1] + ... + s[n-k-1]*s[n-1]."""
    return sum(sum(map(operator.mul, seq, seq[k:])) ** 2 for k in range(1, len(seq)))


def merit(n, e):
    """The merit factor F = n^2 / (2E): higher is better."""
    return n * n / (2 * e)


def start(n):
    """The starting sequence: runs of growing length with alternating sign, beginning with +1
    (one +1, two -1, three +1, four -1, ...), cut to length n."""
    seq, run, sign = [], 1, 1
    while len(seq) < n:
        seq += [sign] * run
        run, sign = run + 1, -sign
    return seq[:n]


def validate(obj, n):
    """The returned object as a list of n values 1 or -1, or None and why not. Two forms are
    accepted: a list of n integers, each 1 or -1 (bools and floats are not integers), or a
    string of n characters, each + (for 1) or - (for -1)."""
    if isinstance(obj, str):
        if len(obj) != n:
            return None, f"returned a string of {len(obj)} characters, not {n}"
        for i, c in enumerate(obj):
            if c not in "+-":
                return None, f"character {i} is {c!r}, not + or -"
        return [1 if c == "+" else -1 for c in obj], None
    if not isinstance(obj, list):
        return None, f"returned {_kind(obj)}, not a list of {n} integers, each 1 or -1, or a string of {n} characters, each + or -"
    if len(obj) != n:
        return None, f"returned {len(obj)} items, not {n}"
    for i, v in enumerate(obj):
        if isinstance(v, bool) or not isinstance(v, int) or v not in (1, -1):
            return None, f"item {i} is {_kind(v)}, not 1 or -1"
    return list(obj), None


def text(seq):
    """The sequence as a string of + (for 1) and - (for -1)."""
    return "".join("+" if v == 1 else "-" for v in seq)


def canonical(seq):
    """The lexicographically smallest text among the images of the sequence under the symmetries that
    leave the energy unchanged: reversal, negating every value, flipping the sign of every second value
    (s[i] -> (-1)^i * s[i]), and all their combinations (eight images in all)."""
    images = []
    for s in (list(seq), [v if i % 2 == 0 else -v for i, v in enumerate(seq)]):    # as it is; every second sign flipped
        for t in (s, [-v for v in s]):                                              # and negated
            images += [text(t), text(t[::-1])]                                      # and reversed
    return min(images)


def signature(seq, e):
    """A short name for a sequence, the same for all its images under the symmetries of `canonical`:
    its energy and the first 8 hex characters of the SHA-1 of its canonical text."""
    return f"{e}/{hashlib.sha1(canonical(seq).encode()).hexdigest()[:8]}"


def from_hex_padded(h, n):
    """Decode a published sequence written as hex: bits read left to right, 4 per hex digit, with zeros
    appended at the end to reach a multiple of 4; the first n bits are the sequence, bit 0 -> +1, bit 1 -> -1.
    Raises ValueError if the hex is too short, more than 3 bits too long, or the padding bits are not zero."""
    bits = _bits(h)
    if len(bits) < n:
        raise ValueError(f"{len(h)} hex digits hold {len(bits)} bits, fewer than {n}")
    if len(bits) - n > 3:
        raise ValueError(f"{len(h)} hex digits hold {len(bits)} bits, more than 3 beyond {n}")
    if any(bits[n:]):
        raise ValueError("the padding bits at the end are not zero")
    return [1 - 2 * b for b in bits[:n]]


def from_hex_skew(h, n):
    """Decode a published skew-symmetric sequence of odd length n. The hex codes only the first
    d = (n+1)//2 values, with leading zero bits added at the front to fill the hex digits; bit 0 -> +1,
    bit 1 -> -1. The rest follows from skew-symmetry: with half = s[0..d-1], for i = 1..d-1 append
    (-1)^i * half[d-1-i]. Raises ValueError if n is even, the hex is too short or more than 3 bits too
    long, or the leading bits are not zero."""
    if n % 2 == 0:
        raise ValueError(f"a skew-symmetric sequence has odd length, not {n}")
    d = (n + 1) // 2
    bits = _bits(h)
    lead = len(bits) - d
    if lead < 0:
        raise ValueError(f"{len(h)} hex digits hold {len(bits)} bits, fewer than {d}")
    if lead > 3:
        raise ValueError(f"{len(h)} hex digits hold {len(bits)} bits, more than 3 beyond {d}")
    if any(bits[:lead]):
        raise ValueError("the padding bits at the front are not zero")
    half = [1 - 2 * b for b in bits[lead:]]
    return half + [(-1) ** i * half[d - 1 - i] for i in range(1, d)]


def _bits(h):
    """The bits of a hex string, read left to right, 4 per digit. Raises ValueError on a character that is not hex."""
    return [int(b) for c in h for b in f"{int(c, 16):04b}"]


def _kind(v):
    if v is None:
        return "None"
    if isinstance(v, bool):
        return f"a bool ({v})"
    if isinstance(v, (list, dict, str)):
        return f"a {type(v).__name__} of length {len(v)}"
    if isinstance(v, (int, float)):
        shown = repr(v) if len(repr(v)) <= 20 else repr(v)[:17] + "..."
        return f"{'an' if isinstance(v, int) else 'a'} {type(v).__name__} ({shown})"
    return f"a {type(v).__name__}"
