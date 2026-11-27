"""How a stage-0 configuration is written into an atom, so the hub's geometry
tracks knob distance.

The hub's structured encoder (src/embedding/structured.rs, wired in
src/main.rs with 2 dims per numeric key and 4 per categorical key) has quirks
this module works around rather than changes:

* Condition keys are laid out by position in sorted key order, so every atom
  carries all 30 keys — a missing key would shift every later key's slot.
* Numeric values are encoded as log10, so 0 and 1 collide and the cosine of
  log-vectors is not a distance on levels. Knob levels are therefore sent as
  *strings*: each `key:value` is hashed to a unit 4-vector.
* Different values of one key hash to pseudo-random 4-vectors whose dot
  products vary. The level tokens below are chosen, per key, so that the four
  level vectors are as close to mutually orthogonal as the hash allows. Each
  changed knob then adds the same squared distance, and the cosine distance
  between two atoms is close to linear in their Hamming distance.
* The statement is constant. Every ant publishes once under a fresh identity,
  so the hub's 60-second (agent, statement) de-duplication never applies, and a
  constant statement contributes nothing to distances.

`replicate_*` functions reproduce the Rust arithmetic so token choice can be
checked offline; the geometry gate checks the real hub.
"""

import itertools
import math

N_KNOBS = 30
N_LEVELS = 4
KNOB_NAMES = [f"k{i:02d}" for i in range(N_KNOBS)]
STATEMENT = "Stage-0 evaluation of one knob configuration."
DOMAIN = "stage0"
OBJECTIVE = "score"

_MASK = 0xFFFFFFFF


def rust_hash(s):
    """`StructuredEncoder::hash_string`: h = h * 31 + byte, wrapping u32."""
    h = 0
    for b in s.encode("utf-8"):
        h = (h * 31 + b) & _MASK
    return h


def categorical_vector(key, value):
    """`StructuredEncoder::encode_categorical_key` with 4 dims."""
    h = rust_hash(f"{key}:{value}")
    v = [math.cos((((h * (i + 1)) & _MASK) % 360) * 2.0 * math.pi / 360.0) for i in range(4)]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n > 0 else v


def atom_type_vector(type_debug_name):
    """`StructuredEncoder::encode_atom_type` (2 dims) for e.g. "Finding"."""
    h = rust_hash(type_debug_name)
    out = []
    for _ in range(2):
        h = (h * 1103515245 + 12345) & _MASK
        out.append((h / _MASK) * 2.0 - 1.0)
    return out


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


# Level tokens per knob, chosen offline so that each knob's four level vectors
# are as close to mutually orthogonal as the hash allows (searched over
# "L0000".."L19999" per key, minimising the largest |dot|). Frozen as a table
# so every process encodes identically and imports instantly.
LEVEL_TOKENS = {
    'k00': ['L0016', 'L0678', 'L1969', 'L0128'],
    'k01': ['L0015', 'L0677', 'L1968', 'L0127'],
    'k02': ['L00000', 'L00074', 'L00129', 'L03798'],
    'k03': ['L0008', 'L0667', 'L0997', 'L0568'],
    'k04': ['L0001', 'L0697', 'L0039', 'L0195'],
    'k05': ['L0022', 'L0076', 'L1978', 'L0275'],
    'k06': ['L00001', 'L00038', 'L00187', 'L00668'],
    'k07': ['L00017', 'L00189', 'L00877', 'L05799'],
    'k08': ['L0009', 'L3999', 'L0091', 'L0469'],
    'k09': ['L0003', 'L0167', 'L0499', 'L2897'],
    'k10': ['L00000', 'L00020', 'L00210', 'L00678'],
    'k11': ['L00000', 'L00029', 'L00110', 'L03899'],
    'k12': ['L00020', 'L00079', 'L01897', 'L06997'],
    'k13': ['L0019', 'L0078', 'L0998', 'L0779'],
    'k14': ['L0004', 'L0127', 'L0967', 'L0201'],
    'k15': ['L00000', 'L00010', 'L00040', 'L00085'],
    'k16': ['L00003', 'L00159', 'L00867', 'L01797'],
    'k17': ['L00010', 'L00047', 'L00098', 'L00369'],
    'k18': ['L0008', 'L0479', 'L0999', 'L1110'],
    'k19': ['L0029', 'L0014', 'L0052', 'L0066'],
    'k20': ['L0024', 'L0188', 'L0979', 'L0999'],
    'k21': ['L0019', 'L0387', 'L0279', 'L0487'],
    'k22': ['L0008', 'L1989', 'L0997', 'L0038'],
    'k23': ['L00000', 'L00014', 'L00036', 'L00389'],
    'k24': ['L0012', 'L0077', 'L0569', 'L0275'],
    'k25': ['L0025', 'L0052', 'L2897', 'L0577'],
    'k26': ['L0000', 'L0085', 'L0029', 'L2000'],
    'k27': ['L00010', 'L00024', 'L00037', 'L00877'],
    'k28': ['L00001', 'L00024', 'L00110', 'L00199'],
    'k29': ['L00008', 'L00178', 'L00211', 'L00897'],
}


def _max_level_dot():
    worst = 0.0
    for k, toks in LEVEL_TOKENS.items():
        vs = [categorical_vector(k, t) for t in toks]
        worst = max(worst, max(abs(_dot(a, b)) for a, b in itertools.combinations(vs, 2)))
    return worst


assert set(LEVEL_TOKENS) == set(KNOB_NAMES) and all(len(v) == N_LEVELS for v in LEVEL_TOKENS.values())
MAX_LEVEL_DOT = _max_level_dot()
_TOKEN_TO_LEVEL = {k: {t: i for i, t in enumerate(v)} for k, v in LEVEL_TOKENS.items()}


def encode(config):
    """Level indices (tuple of N_KNOBS ints) -> atom `conditions` object."""
    return {k: LEVEL_TOKENS[k][lvl] for k, lvl in zip(KNOB_NAMES, config)}


def decode(conditions):
    """Atom `conditions` object -> level indices. Raises on anything foreign."""
    return tuple(_TOKEN_TO_LEVEL[k][conditions[k]] for k in KNOB_NAMES)


def predicted_distance(a, b, type_a="Finding", type_b="Finding"):
    """Cosine distance the hub should report between two atoms with the same
    statement, using the replicated structured encoding (semantic part equal
    and unit norm)."""
    va = [x for k, l in zip(KNOB_NAMES, a) for x in categorical_vector(k, LEVEL_TOKENS[k][l])]
    vb = [x for k, l in zip(KNOB_NAMES, b) for x in categorical_vector(k, LEVEL_TOKENS[k][l])]
    ta, tb = atom_type_vector(type_a), atom_type_vector(type_b)
    num = 1.0 + _dot(ta, tb) + _dot(va, vb)
    na = 1.0 + _dot(ta, ta) + _dot(va, va)
    nb = 1.0 + _dot(tb, tb) + _dot(vb, vb)
    return 1.0 - num / math.sqrt(na * nb)


if __name__ == "__main__":
    print("largest |dot| between level vectors of one knob:", round(MAX_LEVEL_DOT, 4))
    base = tuple(0 for _ in range(N_KNOBS))
    for d in (1, 2, 5, 15, 30):
        other = tuple(1 if i < d else 0 for i in range(N_KNOBS))
        print(f"predicted distance at {d:2d} knobs changed: {predicted_distance(base, other):.4f}")
    print("finding vs negative_result, same config:",
          round(predicted_distance(base, base, "Finding", "NegativeResult"), 4))
