import sys

from .cli import main

if __name__ == "__main__":         # also keeps process-pool workers, which re-import this module, from rerunning it
    sys.exit(main())
