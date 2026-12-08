"""P6, settings and power. Device settings are recipes (platform/recipes.py)
run like dark mode: scope, undo, grants. Wi-Fi off always asks. Sleep,
restart, shut down and sign out ask, list the open apps, then count down ten
seconds with Cancel (act.py). Anything needing an administrator is refused by
name (recipes.DROPPED)."""

from ..command import ASK_FIRST, CHANGE
from ..pack import Pack, Verb, register

P = "P6"
POWER = "backend.companion.platform.power:act"
RECIPES = "backend.companion.platform.recipes:apply"
_WARN = " Unsaved work in open apps may be lost.{open}"


def _power(name: str, question: str, after: str, what: str) -> Verb:
    return Verb(name, P, ASK_FIRST, POWER, {"": after}, card=question + _WARN, undo="none", what=what)


PACK = register(Pack(P, "Settings and power",
                     "Brightness, Bluetooth, Wi-Fi, Night Shift, keep awake, lock; sleep, restart, shut down and "
                     "sign out (ask first, with a countdown); the default browser.",
                     default_on=True, verbs=(
    Verb("device_setting", P, CHANGE, RECIPES, {"": "{line}"}, card="{line}", undo="journal",
         what="Brightness, Bluetooth, Wi-Fi on, Night Shift."),
    Verb("wifi_off", P, ASK_FIRST, RECIPES, {"": "{line}"}, card="Turn Wi-Fi off? You'll be offline.",
         undo="journal", what="Turn Wi-Fi off (asks first)."),
    Verb("keep_awake", P, CHANGE, RECIPES, {"": "{line}"}, card="{line}", undo="journal",
         what="Keep the computer awake for a while."),
    Verb("lock_screen", P, CHANGE, RECIPES, {"": "Locked the screen."}, card="Lock the screen", undo="none",
         what="Lock the screen."),
    _power("sleep", "Put your computer to sleep?", "Putting your computer to sleep now.", "Sleep (asks first)."),
    _power("restart", "Restart your computer?", "Restarting your computer now.", "Restart (asks first)."),
    _power("shut_down", "Shut down your computer?", "Shutting down now.", "Shut down (asks first)."),
    _power("sign_out", "Sign out?", "Signing you out now.", "Sign out (asks first)."),
    Verb("default_browser", P, ASK_FIRST, "backend.companion.platform.apps:default_browser",
         {"asked": "Asked macOS to make {app} your default browser: confirm it in the box that appears.",
          "settings": "Windows only lets you choose that yourself, so I opened Default apps."},
         card="Make {app} your default browser?", undo="none", what="Change the default browser (asks first)."),
)))
