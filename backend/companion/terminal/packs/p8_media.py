"""P8, media and devices (platform/media.py). Playing a file is P1's open.
A screenshot or an eject runs straight away only when the user's words asked
for it; otherwise it gets a card. Print always asks."""

from ..command import ASK_FIRST, CHANGE, READ
from ..pack import Pack, Verb, register

P = "P8"
MEDIA = "backend.companion.platform.media"

PACK = register(Pack(P, "Media and devices",
                     "Pause and skip music, take a screenshot, copy a path or a short file's text, eject a drive, "
                     "print (asks first).",
                     default_on=True, verbs=(
    Verb("media_play_pause", P, READ, f"{MEDIA}:media",
         {"": "Told your music to play or pause.", "closed": "Music isn't open."}, what="Play or pause."),
    Verb("media_next", P, READ, f"{MEDIA}:media",
         {"": "Skipped to the next track.", "closed": "Music isn't open."}, what="Next track."),
    Verb("media_previous", P, READ, f"{MEDIA}:media",
         {"": "Back to the previous track.", "closed": "No music player is open."}, what="Previous track."),
    # the name in quotes and the folder by name (live, 20 Dec: "Saved Screenshot 2026-12-20 ... to your Desktop" was read
    # as a file called "Saved Screenshot ...", which was never found); the picture is on the clipboard too
    Verb("screenshot", P, CHANGE, f"{MEDIA}:screenshot",
         {"": 'Saved the screenshot "{name}" in your {where} folder. The picture is on the clipboard too: paste it '
              'to send it.',
          "noclip": 'Saved the screenshot "{name}" in your {where} folder.'},
         card="Take a screenshot of {target} and save it in your {where} folder?", undo="journal",
         what="A screenshot of the screen or the front window."),
    Verb("copy_path", P, READ, f"{MEDIA}:copy_path", {"": "Copied the path of {name}."}, what="Copy a file's path."),
    Verb("copy_text", P, READ, f"{MEDIA}:copy_text",
         {"": "Copied the text of {name} to the clipboard. It stayed on this computer."},
         what="Copy a short text file's text (only when you ask)."),
    Verb("eject", P, CHANGE, f"{MEDIA}:eject", {"": "Ejected {name}. You can unplug it."},
         card="Eject {name}?", undo="none", what="Eject an external drive."),
    Verb("print_file", P, ASK_FIRST, f"{MEDIA}:print_file", {"": "Sent {name} to {printer}."},
         card="Print {name} on {printer}{pages}?", undo="none", what="Print a document or picture (asks first)."),
)))
