"""C2: find() finds a control again by fingerprint (role, name, path), never
by a saved pixel position."""

from __future__ import annotations

import copy

from backend.companion.platform.fingerprint import THRESHOLD, find, fingerprint, tag_paths


def _window():
    return tag_paths([
        {"kind": "menuitem", "name": "File", "rect": [106, 0, 42, 36]},
        {"kind": "button", "name": "back", "rect": [433, 147, 40, 40]},
        {"kind": "button", "name": "New Folder", "rect": [600, 147, 40, 40]},
        {"kind": "button", "name": "Share", "rect": [988, 141, 37, 52]},
        {"kind": "button", "name": "Eject", "rect": [392, 509, 14, 11]},
        {"kind": "button", "name": "Eject", "rect": [392, 537, 14, 11]},
        {"kind": "edit", "name": "", "rect": [308, 159, 354, 18]},
    ], {"app": "Finder"})


def _fp(name, i=None):
    w = _window()
    c = [x for x in w if x["name"] == name][i or 0]
    return fingerprint(c), c


def test_found_after_it_moves():
    fp, _ = _fp("New Folder")
    moved = _window()
    for c in moved:
        c["rect"] = [c["rect"][0] + 300, c["rect"][1] + 120, c["rect"][2], c["rect"][3]]
    hit, s = find(fp, moved)
    assert hit["name"] == "New Folder" and s == 1.0


def test_found_after_a_small_rename_but_not_an_unrelated_name():
    fp, _ = _fp("New Folder")
    renamed = _window()
    renamed[2]["name"] = "New Folder…"
    hit, s = find(fp, renamed)
    assert hit["name"] == "New Folder…" and s >= THRESHOLD
    other = _window()
    other[2]["name"] = "Delete"
    assert find(fp, other) is None


def test_found_after_a_sibling_is_inserted():
    fp, _ = _fp("New Folder")
    w = [dict(c) for c in _window()]
    for c in w:
        c.pop("path")
    w.insert(1, {"kind": "button", "name": "Group", "rect": [10, 10, 10, 10]})
    tag_paths(w, {"app": "Finder"})
    hit, s = find(fp, w)
    assert hit["name"] == "New Folder" and THRESHOLD <= s < 1.0


def test_two_controls_with_one_name_are_told_apart_by_path():
    fp, c = _fp("Eject", 1)
    hit, _ = find(fp, _window())
    assert hit["path"] == c["path"] and hit["rect"] == c["rect"]


def test_gone_returns_nothing():
    fp, _ = _fp("New Folder")
    gone = [c for c in _window() if c["name"] != "New Folder"]
    assert find(fp, gone) is None


def test_a_different_role_is_never_a_match():
    fp, _ = _fp("New Folder")
    w = copy.deepcopy(_window())
    w[2]["kind"] = "menuitem"
    assert find(fp, w) is None


def test_the_box_is_never_used():
    fp, c = _fp("Share")
    assert set(fp) == {"role", "name", "path"}  # no rect in a fingerprint
