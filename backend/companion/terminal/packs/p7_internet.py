"""P7, internet: download a file the user asked for into Downloads (asks, with
its name, host and size). Opening a web page or searching a site is P1's
open_url. Flushing or changing DNS, proxies and VPNs need an administrator:
the parser refuses them (tiers.NETWORK)."""

from ..command import ASK_FIRST
from ..pack import Pack, Verb, register

P = "P7"

PACK = register(Pack(P, "Internet", "Download a file you ask for into your Downloads folder (asks first).",
                     default_on=True, always_ask=True, verbs=(
    Verb("download", P, ASK_FIRST, "backend.companion.platform.apps:download",
         {"": "Downloaded {name} into Downloads ({size})."},
         card="Download {name}{size} from {host} into your Downloads folder?", undo="journal",
         what="Download a file into Downloads (asks first)."),
)))
