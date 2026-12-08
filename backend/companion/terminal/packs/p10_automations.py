"""P10, automations (terminal/files_auto.py). Making, changing or deleting one
asks first; a run does only what "Always allow" covers."""

from ..command import ASK_FIRST, CHANGE, READ
from ..pack import Pack, Verb, register

P = "P10"
AUTO = "backend.companion.platform.auto"

PACK = register(Pack(P, "Automations",
                     "Tidy a folder on a schedule, or file things as they arrive. A run moves only what you chose "
                     "Always allow for; the rest waits for you.",
                     default_on=True, verbs=(
    Verb("automation_create", P, ASK_FIRST, f"{AUTO}:create", {"": "Made the automation {title}.{note}"},
         card="Make this automation? {plain} It moves files by itself only where you chose Always allow; "
              "otherwise it waits for you.", undo="none", what="Make an automation (asks first)."),
    Verb("automation_change", P, ASK_FIRST, f"{AUTO}:change", {"": "{summary}"}, card="{question}",
         undo="none", what="Pause, resume or retime an automation (asks first)."),
    Verb("automation_delete", P, ASK_FIRST, f"{AUTO}:delete", {"": "Deleted {title}."},
         card="Delete the automation {title}? {plain}", undo="none", what="Delete an automation (asks first)."),
    Verb("automation_list", P, READ, f"{AUTO}:listing", {"": "{summary}"}, what="Your automations."),
    Verb("automation_review", P, CHANGE, "backend.companion.platform.files:move", {"": "Moved {things}."}, card="Move {things}",
         undo="journal", what="Do what an automation is waiting to do."),
)))
