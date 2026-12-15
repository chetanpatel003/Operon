"""P3, apps and processes: what's installed and running, memory and battery,
open an app, quit one by name (asks), install / update / uninstall with
brew or winget (asks), startup items and default apps (asks)."""

from ..command import ASK_FIRST, CHANGE, READ
from ..pack import Pack, Verb, register

P = "P3"
APPS = "backend.companion.platform.apps"
SYSTEM = "backend.companion.platform.system"

TABS = "backend.companion.platform.browser_tabs"

PACK = register(Pack(P, "Apps and processes",
                     "Open, quit, install, update and uninstall apps; see what's running, memory and battery; "
                     "startup items and default apps.",
                     default_on=True, always_ask=True, verbs=(
    Verb("apps_list", P, READ, f"{APPS}:installed", {"": "{summary}"}, what="The apps installed."),
    # PR G: the front browser's tabs and windows (its own AppleScript, or its keys)
    Verb("tab_close", P, CHANGE, f"{TABS}:tab", {"": "Closed the tab. Say \"undo that\" to reopen it."},
         undo="journal", what="Close the front browser tab (undo reopens it)."),
    Verb("window_close", P, CHANGE, f"{TABS}:tab", {"": "Closed the browser window. Say \"undo that\" to reopen it."},
         undo="journal", what="Close the front browser window (undo reopens it)."),
    Verb("tab_new", P, READ, f"{TABS}:tab", {"": "Opened a new tab."}, what="A new tab in the front browser."),
    Verb("tab_reload", P, READ, f"{TABS}:tab", {"": "Reloaded the page."}, what="Reload the front tab."),
    Verb("tab_back", P, READ, f"{TABS}:tab", {"": "Went back."}, what="Back, in the front tab."),
    Verb("tab_forward", P, READ, f"{TABS}:tab", {"": "Went forward."}, what="Forward, in the front tab."),
    Verb("tab_next", P, READ, f"{TABS}:tab", {"": "Next tab."}, what="The next tab."),
    Verb("tab_prev", P, READ, f"{TABS}:tab", {"": "Previous tab."}, what="The previous tab."),
    Verb("tab_goto", P, READ, f"{TABS}:tab", {"": "Switched tabs."}, what="A tab by its number or its site."),
    Verb("launch_app", P, READ, f"{APPS}:launch", {"": "Opened {app}."}, what="Open an installed app."),
    Verb("launch_app_elsewhere", P, ASK_FIRST, f"{APPS}:launch", {"": "Opened {app}."},
         card="Open {app} from {where}? It isn't in your Applications.", undo="none",
         what="Open an app from outside the usual place (asks first)."),
    Verb("open_with", P, READ, f"{APPS}:open_with", {"": "Opened {name} in {app}."}, what="Open a file in a named app."),
    Verb("processes", P, READ, f"{SYSTEM}:processes", {"": "{summary}"}, what="What's using memory or CPU."),
    Verb("memory", P, READ, f"{SYSTEM}:memory", {"": "{summary}"}, what="Memory in use."),
    Verb("system_info", P, READ, f"{SYSTEM}:system_info", {"": "{summary}"}, what="This computer's system version."),
    Verb("battery", P, READ, f"{SYSTEM}:battery", {"": "Battery: {percent}%, {state}.", "none": "No battery here."},
         what="Battery level."),
    Verb("quit_app", P, ASK_FIRST, f"{APPS}:quit", {"": "Quit {app}."},
         card="Quit {app}? Unsaved work in it may be lost.", undo="none", what="Quit an app you named (asks first)."),
    Verb("force_quit_app", P, ASK_FIRST, f"{APPS}:quit", {"": "Force quit {app}."},
         card="Force quit {app}? Unsaved work in it will be lost.", undo="none",
         what="Force quit an app you named (asks first)."),
    Verb("install", P, ASK_FIRST, f"{APPS}:install", {"": "Installed {pkg} with {tool}."},
         card="Install {pkg} with {tool}? It downloads and installs software. You can uninstall it later.",
         undo="none", what="Install an app with Homebrew or winget (asks first)."),
    Verb("uninstall_app", P, ASK_FIRST, f"{APPS}:uninstall_app", {"": "Moved {app} to Oculiz's trash."},
         card="Uninstall {app}? Oculiz moves it to its trash, so Undo can put it back.", undo="journal",
         what="Uninstall a Mac app into Oculiz's trash (asks first)."),
    Verb("uninstall_pkg", P, ASK_FIRST, f"{APPS}:uninstall_pkg", {"": "Uninstalled {pkg} with {tool}."},
         card="Uninstall {pkg} with {tool}? This can't be undone from Oculiz.", undo="none",
         what="Uninstall with Homebrew or winget (asks first)."),
    Verb("upgrade", P, ASK_FIRST, f"{APPS}:upgrade", {"": "Updated {what} with {tool}."},
         card="Update {what} with {tool}? It downloads and installs updates.", undo="none",
         what="Update apps with Homebrew or winget (asks first)."),
    Verb("startup_list", P, READ, f"{APPS}:startup_list", {"": "{summary}"}, what="What starts when you log in."),
    Verb("startup_remove", P, ASK_FIRST, f"{APPS}:startup_remove", {"": "{name} won't start when you log in."},
         card="Stop {name} from starting when you log in?{extra}", undo="journal",
         what="Stop an app starting at login (asks first; Undo puts it back)."),
    Verb("default_app", P, ASK_FIRST, f"{APPS}:default_app",
         {"": "Files ending .{ext} now open with {app}.",
          "settings": "Opened Settings at Default apps: choose {app} for .{ext} there."},
         card="Open .{ext} files with {app} from now on?", undo="journal",
         what="Change which app opens a kind of file (asks first)."),
)))
