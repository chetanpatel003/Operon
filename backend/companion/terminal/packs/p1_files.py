"""P1, files and folders: list, find, sizes, open, reveal, open a web page;
make, move, copy, rename, zip, unzip, trash (into Oculiz's trash); the
settings recipes."""

from ..command import ASK_FIRST, CHANGE, READ
from ..pack import Pack, Verb, register

P = "P1"
FILES = "backend.companion.platform.files"
OPENER = "backend.companion.platform.opener"

PACK = register(Pack(P, "Files and folders",
                     "Find, open and show files and folders; move, copy, rename, zip and tidy them in folders you allow.",
                     default_on=True, verbs=(
    Verb("cd", P, READ, "", what="Where relative paths start (no action)."),
    Verb("list", P, READ, f"{FILES}:list_dir", {"": "{summary}"}, what="What's in a folder."),
    Verb("find", P, READ, f"{FILES}:search", {"": "{summary}", "none": "No {what} found in {where}."},
         what="Find files by name, kind, size or date."),
    Verb("size", P, READ, f"{FILES}:size", {"": "{name} uses {size}."}, what="How much space a folder or file uses."),
    Verb("info", P, READ, f"{FILES}:stat", {"": "{name}: {kind}, {size}, changed {when}."}, what="A file's details."),
    Verb("open", P, READ, f"{OPENER}:open_path",
         {"": "Opened {name}.", "folder": "Opened {name} in {file_manager}.", "app": "Opened {name} in {app}.",
          "behind": "{name} is open; click it in the taskbar to bring it up."},
         what="Open a document, picture, video or folder."),
    Verb("reveal", P, READ, f"{OPENER}:reveal", {"": "Showed {name} in {file_manager}."},
         what="Show a file in Finder or File Explorer."),
    Verb("open_url", P, READ, f"{OPENER}:open_url", {"": "Opened {title}."}, what="Open a web page."),
    Verb("open_risky", P, ASK_FIRST, f"{OPENER}:open_path", {"": "Opened {name}."},
         card="Open {name}? It's {a_kind}, which can run programs on this computer.", undo="none",
         what="Open an app, installer, disk image, script or shortcut (asks first)."),
    Verb("make_folder", P, CHANGE, f"{FILES}:make_folder", {"": "Made the folder {name} in {where}."},
         card="Make the folder {name} in {where}", undo="journal", what="Make a folder."),
    Verb("touch", P, CHANGE, f"{FILES}:touch", {"": "Made the empty file {name} in {where}."},
         card="Make the empty file {name} in {where}", undo="journal", what="Make an empty file."),
    Verb("move", P, CHANGE, f"{FILES}:move", {"": "Moved {things} to {where}."},
         card="Move {things} to {where}", undo="journal", what="Move files and folders."),
    Verb("copy", P, CHANGE, f"{FILES}:copy", {"": "Copied {things} to {where}."},
         card="Copy {things} to {where}", undo="journal", what="Copy files and folders."),
    Verb("rename", P, CHANGE, f"{FILES}:rename", {"": "Renamed {old} to {new}."},
         card="Rename {old} to {new}", undo="journal", what="Rename a file or folder."),
    Verb("trash", P, CHANGE, f"{FILES}:trash", {"": "Moved {things} to Oculiz's trash."},
         card="Move {things} to Oculiz's trash", undo="journal",
         what="Delete, safely: into Oculiz's trash, where Undo can put it back."),
    Verb("zip", P, CHANGE, f"{FILES}:zip_paths", {"": "Made {name} in {where} ({things})."},
         card="Zip {things} into {name} in {where}", undo="journal", what="Zip files or folders."),
    Verb("unzip", P, CHANGE, f"{FILES}:unzip", {"": "Unzipped {name} into {where} ({things})."},
         card="Unzip {name} into {where}", undo="journal", what="Unzip an archive."),
    Verb("setting", P, CHANGE, "backend.companion.platform.recipes:apply", {"": "{line}"},
         card="{line}", undo="journal", what="Dark mode, volume, wallpaper."),
    Verb("empty_oculiz_trash", P, ASK_FIRST, f"{FILES}:empty_trash",
         {"": "Emptied Oculiz's trash: {size} freed."},
         card="Empty Oculiz's trash? {size} of files ({things}) will be deleted for good. This can't be undone.",
         undo="none", what="Empty Oculiz's own trash (asks first; can't be undone)."),
)))
