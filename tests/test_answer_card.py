"""The answer card holds the whole answer, not just its last sentence.

"who is Ravi Shastri" came back as three spoken lines; the card showed only the
third ("He later served with great success as the head coach..."). companion.js
replaced the card's text on every line_start. It now adds each line through
frontend/answer-text.js. The streaming test runs that file under Node with a
three-sentence answer; the others check companion.js really uses it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"

THREE = [
    "Ravi Shastri is a former Indian cricketer.",
    "He played as an all-rounder in the 1980s.",
    "He later served with great success as the head coach of the Indian national cricket team.",
]

HARNESS = r"""
const A = require(process.argv[2]);
const lines = JSON.parse(process.argv[3]);
const card = A.create();
const shown = [];                       // what the card holds after each line_start
lines.forEach((text, i) => shown.push(A.add(card, "L" + i, text)));
A.add(card, "L1", lines[1]);            // a line seen again is not added twice
A.add(card, "Lx", "   ");               // an empty line adds nothing
console.log(JSON.stringify({ shown, whole: A.whole(card) }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_a_three_sentence_answer_is_all_on_the_card(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(HARNESS, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(FRONT / "answer-text.js"), json.dumps(THREE)],
                         capture_output=True, text=True, timeout=30, check=True).stdout
    got = json.loads(out)
    assert got["shown"][0] == THREE[0]                       # grows as each line is spoken
    assert got["shown"][1] == " ".join(THREE[:2])
    assert got["shown"][2] == " ".join(THREE)
    assert got["whole"] == " ".join(THREE)                   # and ends holding all three
    assert all(s in got["whole"] for s in THREE)


def test_the_card_no_longer_swaps_in_the_spoken_line():
    js = (FRONT / "companion.js").read_text(encoding="utf-8")
    start = js.index('case "line_start"')
    block = js[start:start + 900]
    assert "OculizAnswerText.add(t.said, ev.id, line.text)" in block
    assert not re.search(r"showBubble\(\{\s*say:\s*line\.text\s*\}\)", block)   # the old, replacing call


def test_the_page_loads_the_helper_before_companion_js():
    html = (FRONT / "companion.html").read_text(encoding="utf-8")
    assert html.index("answer-text.js") < html.index("companion.js")
