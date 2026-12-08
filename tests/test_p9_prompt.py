"""Phase 9: the Files prompt shows a worked example for every new pack, in both dialects, and none of them
borrows a name from the new eval prompts' files or the canned computer."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

import p9_canned as C
from backend.companion.terminal import parse, prompt, switches

HERE = Path(__file__).resolve().parent
DIALECTS = ("bash", "powershell")
CANNED = ["Home Network", "Backup Disk", "HP_LaserJet", "HP LaserJet", "USB Receiver", "Magic Keyboard",
          "Old Speaker", "example.com", "Safari"]


def _examples(dialect):
    return prompt.POWERSHELL_EXAMPLES if dialect == "powershell" else prompt.BASH_EXAMPLES


def _lines(dialect):
    return [x[2:] for x in _examples(dialect).splitlines() if x.startswith("> ") and x != "> done"]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_every_new_pack_has_an_example(dialect):
    shown = set()
    for line in _lines(dialect):
        r = parse.parse(f"```{dialect}\n{line}\n```", home="/Users/demo", dialect=dialect,
                        win=dialect == "powershell", log=False)
        shown |= {switches.pack_of(c.verb) for c in r.commands if c.status == "ok"}
    assert {"P5", "P6", "P7", "P8", "P9", "P10"} <= shown, sorted(shown)


def _phase9_names() -> set[str]:
    names = set(CANNED)
    for p in yaml.safe_load((HERE / "files_eval" / "prompts.yaml").read_text(encoding="utf-8"))["prompts"]:
        for rel in p.get("files") or {}:
            names.add(rel.rsplit("/", 1)[-1])
    assert "tool.dmg" in names and "reports.pdf" in names and C.MAC  # the check has something to find
    return names


@pytest.mark.parametrize("dialect", DIALECTS)
def test_no_name_from_the_new_prompts_or_the_canned_computer(dialect):
    text = _examples(dialect).lower()
    assert [n for n in _phase9_names() if n.lower() in text] == []
