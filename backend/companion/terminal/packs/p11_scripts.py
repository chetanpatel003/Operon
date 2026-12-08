"""P11, scripts: when no command covers a task, the model writes a short Python
script. It always asks on a card that shows all of it, runs in its own fenced
process (no programs, no network, approved folders only), and Undo puts back
what it changed."""

from ..command import ASK_FIRST
from ..pack import Pack, Verb, register

P = "P11"

PACK = register(Pack(P, "Scripts",
                     "For jobs no command covers, write a short script, show it to you, and run it with no internet, "
                     "no other programs and only your approved folders.",
                     default_on=True, always_ask=True, verbs=(
    Verb("script", P, ASK_FIRST, "backend.companion.platform.script:run", {"": "Ran the script."},
         card="Run this script?", undo="journal", what="Run a short script you've seen and confirmed."),
)))
