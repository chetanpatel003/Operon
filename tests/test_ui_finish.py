"""The app's finish: Settings is short rows, one sound set reaches every window, the colours stay black, emerald and mint."""

from __future__ import annotations

import re
from pathlib import Path

FRONT = Path(__file__).resolve().parents[1] / "frontend"


def read(name: str) -> str:
    return (FRONT / name).read_text(encoding="utf-8")


def settings_html() -> str:
    h = read("index.html")
    a = h.index('<div class="settings-panels">')
    return h[a:h.index("</section>", a)]


def test_settings_has_no_paragraphs():
    h = settings_html()
    assert "<p " not in h and "<p>" not in h and "<small" not in h
    hints = re.findall(r'class="set-hint[^>]*>([^<]*)<', h)
    assert all(len(t.split()) <= 8 for t in hints), hints


def test_every_settings_row_has_one_control_and_every_id_the_code_uses_exists():
    h = settings_html()
    for id_ in set(re.findall(r'\$\("#(cmp\w+)"\)', read("extras.js"))) | {"cmpEngine", "cmpLeaves", "cmpLive", "cmpEngineMore", "cmpPacks",
               "cmpAutopilot", "cmpTrash", "cmpGrants", "cmpDid", "cmpPolicies", "cmpDebugTrace", "cmpMic", "cmpMicNote", "setSound", "setSoundLevel"}:
        assert h.count(f'id="{id_}"') == 1, id_
    rows = re.split(r'(?=<(?:label|div) class="set-row)', h)[1:]
    assert rows and all("set-ctl" in r for r in rows)


def test_one_sound_set_in_every_window():
    for page, code in (("index.html", "app.js"), ("companion.html", "companion.js"), ("quickpanel.html", "quickpanel.js")):
        h = read(page)
        assert h.index("sounds.js") < h.index(f'src="{code}'), page
    s = read("sounds.js")
    for name in ("click", "on", "off", "open", "close", "think", "card", "done", "error", "listen", "send"):
        assert re.search(rf"\n    {name}: \(t\) =>", s), name
    assert "ac.suspend()" in s  # a silent Oculiz holds no audio device
    assert "exponentialRampToValueAtTime(0," not in s


def test_the_sounds_the_code_asks_for_exist():
    names = set(re.findall(r"\n    (\w+): \(t\) =>", read("sounds.js")))
    used = set(re.findall(r'\bsound\("(\w+)"\)', read("companion.js"))) | set(re.findall(r'data-sound="(\w+)"', read("index.html") + read("quickpanel.html")))
    assert used - {"none"} <= names and {"think", "listen", "send"} <= used


def test_the_card_arrives_where_it_stands():
    js, css = read("companion.js"), read("companion.css")
    assert "bubble.style.transform =" not in js and "els.bubble.style.translate" in js  # its arrival is a transform of its own
    assert "to { opacity: 1; transform: none; }" in css.split("@keyframes bubbleIn", 1)[1].split("\n", 1)[0]


def test_no_blue_or_purple_light():
    for name in ("companion.css", "onboarding.css", "premium.css", "companion.html", "quickpanel.html"):
        css = read(name)
        for colour in ("#4f7cff", "#1c6dff", "#7b4dff", "#2b7bff", "#b061ff", "79, 124, 255", "110, 190, 255"):
            assert colour not in css, (name, colour)


def test_nothing_follows_the_cursor():
    """The user, 18 Dec: no ring by the cursor, now that Oculiz has its own pointer."""
    html, js, css = read("companion.html"), read("companion.js"), read("companion.css")
    assert 'id="buddy"' not in html and "#buddy" not in js + css and "requestAnimationFrame(frame)" not in js
    root = FRONT.parent / "backend"
    for src in ((root / "settings.py"), (root / "companion" / "routes.py")):
        s = src.read_text(encoding="utf-8")
        assert "cursor_style" not in s and "show_buddy" not in s
    assert "Ring by the cursor" not in read("index.html") and "cursor_style" not in read("extras.js")


def test_talking_still_shows_that_oculiz_hears_you():
    html, js = read("companion.html"), read("companion.js")
    assert 'id="voice"' in html and 'id="edge"' in html
    assert 'mood === "listening" || mood === "dictating"' in js and "#voice > i" in js
    assert ': (vw() - w) / 2' not in js.split("function showVoice", 1)[0] and "!orb.shown ?" in js  # also without the orb


def test_every_window_moves_the_same_way():
    motion = read("motion.css")
    assert "--spring-pop" in motion and "--spring-glide" in motion and "@supports (transition-timing-function: linear(0, 1))" in motion
    for page, css in (("index.html", "premium.css"), ("companion.html", "companion.css")):
        h = read(page)
        assert "motion.css" in h and h.index("motion.css") < h.index(css)
    for name in ("companion.css", "premium.css"):
        assert "prefers-reduced-motion: reduce" in read(name)
    # an entrance must let go of the orb, or its own hover and lean never show
    assert "orbIn 0.6s var(--spring-pop) backwards" in read("companion.css")
