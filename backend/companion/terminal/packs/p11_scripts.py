"""P11, scripts: when no command covers a task, the model writes a short Python
script. It always asks on a card that shows all of it, runs in its own fenced
process (no programs, no network, approved folders only), and Undo puts back
what it changed.

F112: turned off and unreachable until a sandbox design is approved (the audit
hook in script_child.py is not a sandbox). APPROVED is the code's own switch:
while it is False the pack is off in Settings and can't be turned on, the Files
prompt doesn't offer scripts, a ```python block is refused with LINE, a request
to run a script or Python gets LINE with no model call, and platform/script.py
starts nothing. The code stays, so the approved design can build on it."""

from ..command import ASK_FIRST
from ..pack import Pack, Verb, register

P = "P11"
APPROVED = False  # F112: True only after the user approves a sandbox design
LINE = "Oculiz can't run scripts yet."

PACK = register(Pack(P, "Scripts",
                     "For jobs no command covers, write a short script, show it to you, and run it with no internet, "
                     "no other programs and only your approved folders.",
                     default_on=False, always_ask=True, verbs=(
    Verb("script", P, ASK_FIRST, "backend.companion.platform.script:run", {"": "Ran the script."},
         card="Run this script?", undo="journal", what="Run a short script you've seen and confirmed."),
)))


def allowed() -> bool:
    """Scripts may be offered, parsed and run: approved in code AND switched on in Settings."""
    if not APPROVED:
        return False
    from .. import switches

    return P not in switches.off()
