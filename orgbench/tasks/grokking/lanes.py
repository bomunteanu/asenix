"""At most a fixed number of training runs at once on this machine, across every orgbench process.

A lane is a file in FOLDER, held with an exclusive `flock` for the length of one run. The lock belongs to the
holder's open file, so a lane frees itself when its holder ends, however it ends. The lanes are named by device:
cpu0 to cpu{C-1} for runs on the CPU and mps0 to mps{G-1} for runs on the Mac's GPU, where "C G" is read from the
environment variable ORGBENCH_LANES (default "10 0"). A caller waits for whichever lane frees first, trying the GPU
lanes first.
"""
import contextlib
import fcntl
import os
import tempfile
import time

FOLDER = os.path.join(tempfile.gettempdir(), "orgbench-lanes")
DEFAULT = "10 0"              # lanes on the CPU and on the GPU when ORGBENCH_LANES is not set
POLL = 0.2                    # seconds between attempts while every lane is taken


def names():
    """Every lane of this machine, GPU lanes first."""
    text = os.environ.get("ORGBENCH_LANES", DEFAULT)
    try:
        cpu, gpu = (int(x) for x in text.split())
    except ValueError:
        raise ValueError(f'ORGBENCH_LANES must be two whole numbers, "CPU GPU", not {text!r}')
    if cpu < 0 or gpu < 0 or cpu + gpu == 0:
        raise ValueError(f"ORGBENCH_LANES must name at least one lane and no negative number, not {text!r}")
    return [f"mps{i}" for i in range(gpu)] + [f"cpu{i}" for i in range(cpu)]


@contextlib.contextmanager
def lane(folder=None):
    """Hold one lane for the length of the block, waiting until one is free. Yields its device, "cpu" or "mps"."""
    folder = folder or FOLDER
    os.makedirs(folder, exist_ok=True)
    order = names()
    while True:
        for name in order:
            f = open(os.path.join(folder, name), "a")
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                f.close()
                continue
            try:
                yield name.rstrip("0123456789")
            finally:
                f.close()                    # closing the file releases the lock
            return
        time.sleep(POLL)
