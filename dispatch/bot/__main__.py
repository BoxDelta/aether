"""``python -m dispatch.bot`` (ADR-042 decision 1)."""

import sys

from dispatch.bot.service import main

if __name__ == "__main__":
    sys.exit(main())
