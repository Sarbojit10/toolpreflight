"""Allow running `python -m toolpreflight`."""

import sys

from toolpreflight.cli import main

if __name__ == "__main__":
    sys.exit(main())
