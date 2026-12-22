"""Live, 21 Dec (a model comparison): two Files problems every model hit.
1. "find the file called X" asked "Which folder?": scope read the noun "file" as the verb that moves files.
2. With no folder named, the model was told FOLDER: Documents (the first approved one) though Documents, Downloads,
   Desktop and Pictures were all searched, so it said "outside the selected Documents folder"."""

from __future__ import annotations

import pytest

from backend.companion import files_loop, scope


@pytest.mark.parametrize("words", [
    "find the file called budget.xlsx", "find the file named budget", "search for a file called notes",
    "where is the file called trades", "show me the file named resume", "is there a file called x.pdf",
])
def test_a_find_that_names_a_file_is_a_look_not_a_change(words):
    assert scope.files_rules(words, "folder") == (), words


@pytest.mark.parametrize("words", [
    "file these invoices under Taxes", "file them away", "file it", "file my receipts in the Taxes folder",
    "move the pdf to Documents", "put the photos in Pictures",
])
def test_filing_and_moving_are_still_changes(words):
    assert any(r.action == "move" for r in scope.files_rules(words, "folder")), words


def test_no_folder_named_says_every_folder_looked_in():
    msg = files_loop.build_user("find the file called x", "/Users/a/Documents", [], 1, 8000, 3,
                                looked=["/Users/a/Documents", "/Users/a/Downloads", "/Users/a/Desktop"])
    first = msg.splitlines()[0]
    assert first.startswith("FOLDER: none named") and all(x in first for x in ("Documents", "Downloads", "Desktop"))


def test_a_named_or_single_folder_is_said_as_before():
    one = files_loop.build_user("tidy", "/Users/a/Downloads", [], 1, 8000, 3, looked=["/Users/a/Downloads"])
    assert one.startswith("FOLDER: ") and "none named" not in one
    assert files_loop.build_user("tidy", "/Users/a/Downloads", [], 1, 8000, 3).startswith("FOLDER: ")
