"""Where the checkout is.

config knows where the installed package is, which is not the same thing:
docs/ and tools/ live in the repository and are not shipped. Tests that run
the feed builder or read the example feed ask here instead.
"""
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
