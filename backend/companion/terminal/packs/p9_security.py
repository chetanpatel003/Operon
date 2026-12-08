"""P9, backup and security (platform/protect.py). Starting a backup or a scan
asks first. macOS has no built-in on-demand scanner, and says so."""

from ..command import ASK_FIRST, READ
from ..pack import Pack, Verb, register

P = "P9"
PROTECT = "backend.companion.platform.protect"

PACK = register(Pack(P, "Backup and security",
                     "Start a backup or a virus scan (asks first); list installers, scripts and disk images in your "
                     "Downloads and where they came from.",
                     default_on=True, verbs=(
    Verb("backup_now", P, ASK_FIRST, f"{PROTECT}:backup_now", {"": "Started a {what} backup."},
         card="Start a {what} backup now?", undo="none", what="Start a backup now (asks first)."),
    Verb("virus_scan", P, ASK_FIRST, f"{PROTECT}:virus_scan", {"": "{summary}"},
         card="Run a Windows Defender quick scan now? It can take a few minutes.", undo="none",
         what="A Defender quick scan on Windows (asks first)."),
    Verb("suspicious", P, READ, f"{PROTECT}:suspicious", {"": "{summary}"},
         what="Installers, scripts and disk images in Downloads, and where they came from."),
)))
