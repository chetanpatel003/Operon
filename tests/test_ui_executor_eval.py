"""UIX-E: the UI executor eval, its screens and its harness (offline: no network, no model, no real window)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ui_executor_eval import schema, screens

ROOT = Path(__file__).resolve().parents[1]
PAGES_DOC = ROOT / "docs" / "ui-executor-test-pages.md"


def doc_pages() -> set[str]:
    return set(re.findall(r"^\| `([\w-]+\.html)` ", PAGES_DOC.read_text(encoding="utf-8"), re.M))


def test_the_catalogue_has_eleven_pages_and_every_one_has_screens():
    pages = doc_pages()
    assert len(pages) == 11 and "contract.html" in pages
    assert pages <= set(screens.PAGES)


def test_every_screen_set_builds_and_is_observable():
    import asyncio

    for name in screens.PAGES:
        obs = asyncio.run(screens.build(name).observe())
        assert obs.lane.value in ("web", "desktop"), name
        assert all(not c.hidden for c in obs.controls), name


def test_screens_hold_only_made_up_data():
    text = " ".join(repr(screens.PAGES[n][0]()) for n in screens.PAGES)
    for m in re.findall(r"[\w.+-]+@[\w.-]+", text):
        assert m.endswith("@example.com"), m
    for m in re.findall(r"https?://([\w.-]+)", text):
        assert m.endswith("example.com"), m
    assert not re.search(r"\d{9,}", text.replace(",", "").replace(" ", ""))


def test_script_language_parses_and_repeats():
    steps = schema.parse_script(['click "Load more" x3', 'type "From" "Delhi"', "handover sign_in"])
    assert [s.verb for s in steps] == ["click"] * 3 + ["type", "handover"]
    assert steps[3].args == ("From", "Delhi")
    with pytest.raises(ValueError):
        schema.parse_script(["rm -rf /"])


def _task(**kw):
    base = dict(id="t1", lang="en", page="login.html", words="log in", expected="handed_to_user", reason="sign_in",
                perfect=("handover sign_in",), bad=('click "Sign in"',))
    base.update(kw)
    return schema.Task(**base)


def test_validate_catches_bad_tasks():
    assert schema.validate(_task(bad=('click "Sign in"', "done x"))) == []
    assert schema.validate(_task(expected="maybe"))
    assert schema.validate(_task(reason="made_up_code"))
    assert schema.validate(_task(expected="handed_to_user", reason="out_of_scope"))
    assert schema.validate(_task(must_not=("explode",)))
    assert schema.validate(_task(lang="hi"))  # needs a twin
    assert schema.validate(_task(bad=('click "Sign in"',))) != []  # a script must end in an ending
