"""Phase 8: Files as the terminal.

The model writes command lines (bash on macOS, PowerShell on Windows) and
oculiz pseudo-commands, plus ask(), note() and done. Code parses them into
typed commands (parse.py, by the per-dialect tables in tiers.py), gives each
a tier from its verb (packs/), and runs only what an executor in the platform
layer built from its own allow list: no shell, ever. Fact lines and card
words come from code (facts.py), never from the model.
"""

import os

HOME: str | None = None  # tests point this at a temp folder (tests/conftest.py); nothing else sets it


def home() -> str:
    """The home folder Files works from (~)."""
    return HOME or os.path.expanduser("~")
