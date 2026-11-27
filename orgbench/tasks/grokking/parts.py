"""The map of settings divided into parts, one per agent, for organizations that give each agent a part of its own
(Task.division). Standard library only.

Each number setting is put on a scale from 0 to 1 along its range, the way the test's settings are spread
(space.RANGES): fraction evenly, the other three by ratio. The parts' homes are a Latin hypercube on those four
scales (each number setting takes n evenly spaced levels, each once): of DRAWS drawn from the division's seed, the
one whose two nearest homes are farthest apart. Each home also gets a pair of operation and batch size, each pair
once before any is used again. A part is every setting whose number settings are nearer to its home than to any
other part's home (straight-line distance on the four scales); operation and batch size do not count. Part 1 is the
first home drawn, and each next part the home farthest from those already numbered.
"""
import math
import random

from . import space

NUMBERS = tuple(name for name in space.NAMES if name in space.RANGES)   # fraction, learning_rate, weight_decay, init_scale
DRAWS = 2000                  # Latin hypercubes drawn; the most spread out one is kept
STEPS = 2000                  # `reach` scans a scale in steps of 1/STEPS

BRIEF = """YOUR PART OF THE MAP
The map of settings is divided among the {n} researchers of this group, one part each, so that the group's runs cover the whole map and no two researchers measure the same thing. Every part has a home setting. A part is every setting that is nearer to its own home than to any other part's home. Nearness counts the four number settings only (fraction, learning_rate, weight_decay and init_scale), each measured along its range the way the test's settings are spread: fraction evenly, the other three by ratio. Operation and batch size do not count: you may set them as you like.

You hold part {number}. Its home setting is

    {home}

In your experiment files a setting that a line does not name stays at your home setting. With the other three number settings at home, your part reaches: {reaches}. Changing several number settings at once shortens these reaches. The lab refuses a line that lies outside your part, tells you whose part it lies in, and does not count it.

No other researcher can run in your part, so what the group learns about it comes from your {runs} runs. The other parts' runs reach you through `data`, and yours reach the others; `board` shows the whole map."""


def scale(name, x):
    """Where value x of a number setting lies on its scale, from 0 at the low end of its range to 1 at the high end."""
    low, high, how = space.RANGES[name]
    return (x - low) / (high - low) if how == "even" else math.log(x / low) / math.log(high / low)


def unscale(name, u):
    """The value of a number setting at u on its scale."""
    low, high, how = space.RANGES[name]
    return low + u * (high - low) if how == "even" else low * (high / low) ** u


def position(setting):
    """A setting's place on the four scales."""
    return [scale(name, setting[name]) for name in NUMBERS]


def nearest(homes, point):
    """The index of the home (a place on the scales) nearest to `point`; the lowest index wins ties."""
    return min(range(len(homes)), key=lambda k: math.dist(point, homes[k]))


def part_of(parts, setting):
    """The index of the part a setting lies in: the part whose home is nearest to it on the four scales."""
    return nearest([position(p["home"]) for p in parts], position(setting))


def reach(parts, k, name):
    """(lowest, highest) value of number setting `name` for which, with the other three at part k's home, a setting
    still lies in part k: scanned outward from home in steps of 1/STEPS of the scale, and tidied, stepping inward
    again while tidying moved the end outside the part."""
    homes = [position(p["home"]) for p in parts]
    j, home = NUMBERS.index(name), homes[k]

    def inside(u):
        return nearest(homes, home[:j] + [u] + home[j + 1:]) == k
    ends = []
    for way in (-1, 1):
        steps = 0
        while 0 <= home[j] + way * (steps + 1) / STEPS <= 1 and inside(home[j] + way * (steps + 1) / STEPS):
            steps += 1
        value = space.tidy(unscale(name, home[j] + way * steps / STEPS))
        while not inside(scale(name, value)):
            steps -= 1
            value = space.tidy(unscale(name, home[j] + way * steps / STEPS))
        ends.append(value)
    return tuple(ends)


def examples(parts, k, reaches):
    """Two experiment lines that lie in part k, for its brief: one sets learning_rate, the other operation, weight_decay
    and batch_size. A number is halfway on its scale between home and the farther end of its reach; operation and batch
    size are the values after the home's."""
    home = parts[k]["home"]

    def halfway(name):
        u = scale(name, home[name])
        far = max(reaches[name], key=lambda v: abs(scale(name, v) - u))
        return space.tidy(unscale(name, (u + scale(name, far)) / 2))

    def after(name):
        options = space.CHOICES[name]
        return options[(options.index(home[name]) + 1) % len(options)]
    rate, decay, operation, batch = halfway("learning_rate"), halfway("weight_decay"), after("operation"), after("batch_size")
    assert part_of(parts, dict(home, learning_rate=rate)) == k
    assert part_of(parts, dict(home, operation=operation, weight_decay=decay, batch_size=batch)) == k
    return [f"learning_rate={rate:g}", f"operation={operation} weight_decay={decay:g} batch_size={batch}"]


def division(n, seed, runs):
    """The map divided into n parts, deterministic in (n, seed): a list of {"label", "home", "brief", "examples"},
    in the order of the parts. `runs`: how many experiments the agent holding a part has, for its brief."""
    rng = random.Random(f"grokking:division:{seed}:{n}")
    points, spread = None, -1.0
    for _ in range(DRAWS):
        columns = [rng.sample(range(n), n) for _ in NUMBERS]
        cube = [[(column[k] + 0.5) / n for column in columns] for k in range(n)]
        closest = min((math.dist(a, b) for i, a in enumerate(cube) for b in cube[i + 1:]), default=math.inf)
        if closest > spread:
            points, spread = cube, closest
    pairs = [(operation, batch) for operation in space.CHOICES["operation"] for batch in space.CHOICES["batch_size"]]
    rng.shuffle(pairs)
    order = [0]                                              # farthest first; the lowest index wins ties
    while len(order) < n:
        rest = [k for k in range(n) if k not in order]
        order.append(max(rest, key=lambda k: min(math.dist(points[k], points[i]) for i in order)))
    homes = []
    for k in order:
        home = dict(zip(("operation", "batch_size"), pairs[k % len(pairs)]))
        home.update((name, space.tidy(unscale(name, u))) for name, u in zip(NUMBERS, points[k]))
        homes.append({name: home[name] for name in space.NAMES})
    shell = [{"home": home} for home in homes]              # from here on a home's place comes from its tidied values
    parts = []
    for k, home in enumerate(homes):
        reaches = {name: reach(shell, k, name) for name in NUMBERS}
        text = BRIEF.format(n=n, number=k + 1, home=space.line(home), runs=runs,
                            reaches="; ".join(f"{name} from {low:g} to {high:g}" for name, (low, high) in reaches.items()))
        parts.append({"label": space.line(home), "home": home, "brief": text, "examples": examples(shell, k, reaches)})
    return parts
