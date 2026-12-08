"""P4, storage and cleanup: free space, caches, the system Trash, developer
junk (only when named). Everything here that changes something asks first."""

from ..command import ASK_FIRST, READ
from ..pack import Pack, Verb, register

P = "P4"
SYSTEM = "backend.companion.platform.system"
FILES = "backend.companion.platform.files"

PACK = register(Pack(P, "Storage and cleanup",
                     "How much space is left and what uses it; clear caches, empty the Trash, remove developer junk "
                     "you name.",
                     default_on=True, always_ask=True, verbs=(
    Verb("disk_free", P, READ, f"{SYSTEM}:disk", {"": "{summary}"}, what="Free and total disk space."),
    Verb("caches_clear", P, ASK_FIRST, f"{FILES}:trash", {"": "Moved {size} of caches to Oculiz's trash."},
         card="Move {size} of caches ({where}) to Oculiz's trash? Apps may be slower the first time.",
         undo="journal", what="Clear caches into Oculiz's trash (asks first)."),
    Verb("empty_system_trash", P, ASK_FIRST, f"{SYSTEM}:empty_system_trash", {"": "Emptied the {bin}: {size} freed."},
         card="Empty the {bin}? {size} ({things}) will be deleted for good. This can't be undone.", undo="none",
         what="Empty the Trash or Recycle Bin (asks first; can't be undone)."),
    Verb("dev_junk", P, ASK_FIRST, f"{FILES}:trash", {"": "Moved {things} ({size}) to Oculiz's trash."},
         card="Move {things} ({size}) in {where} to Oculiz's trash? They're rebuilt when a project needs them.",
         undo="journal", what="Remove node_modules or Xcode DerivedData you named (asks first)."),
)))
