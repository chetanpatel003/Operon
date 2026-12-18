"""UIX-R R10: what Chetan's Mac checks 52-53 found on the a304800 build (the executor still ships OFF).

F262 (check 52)  Autopilot off: a web task (one autopilot_kind reads as "do" or "ask", the requests that would go to
                 Autopilot when on) got the Files model ("I cannot browse live websites..."). Now: the code line
                 "Autopilot is off. You can turn it on in Settings.", no model call, nothing made, trace setting_off.
F263 (check 53)  "turn on autopilot", "enable autopilot_enabled" went to Query and the model made up an answer. Now,
                 whatever the setting: a code line saying where the switch is; the setting never changes from words.
F261             Settings > Tasks on screen: each switch on its own row (.cmp-pack is a block).
Offline: the replay harness (a recorded snapshot, a scripted model), tripwires on anything Autopilot would make."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from companion_replay import Replay

from backend import settings
from backend.companion import router
from backend.companion import router_rules as rules
from backend.companion.autopilot import errors as ap_errors
from tests.test_uix_z2_wiring import tripwires  # noqa: F401  (the fixture)

ROOT = Path(__file__).resolve().parents[1]
OFF_LINE = "Autopilot is off. You can turn it on in Settings."
CHECK_52 = "find flights from Delhi to Mumbai on http://127.0.0.1:7852/flight-search.html on 20 December 2026"
WEB = [CHECK_52, "find flights from Delhi to Mumbai on the 20th on flights.example.com",
       "book a table for two on opentable.com", "fill out this form", "order a pizza on dominos.co.in",
       "flight dhoondo Delhi se Mumbai 20 December ko"]
SWITCH = ["turn on autopilot", "enable autopilot_enabled", "turn autopilot off", "switch on Autopilot mode",
          "set autopilot_enabled to true", "enable Let Oculiz do tasks on screen", "autopilot chalu kar do",
          "autopilot band karo", "autopilot on karo", "please activate autopilot", "disable tasks on screen"]
NOT_ROUTED = ["find the PDF from last week", "tidy my Downloads", "what's in ~/Documents", "who wrote Hamlet?",
              "rename these screenshots by date", "what is autopilot?", "how do I book a flight on this site"]


@pytest.fixture
def replay(monkeypatch, tmp_path):
    from backend.companion.autopilot import turn as ap_turn

    monkeypatch.setattr(ap_turn, "DRIVER_FACTORY", None)
    monkeypatch.setattr(ap_turn, "DECIDER_FACTORY", None)
    return Replay(monkeypatch, tmp_path)


def _route(text, on=False):
    return router.route(router.Request(text=text, autopilot=on))


# -- the router ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", WEB)
def test_off_a_web_task_gets_the_off_line_before_files_and_query(text):
    r = _route(text)
    # Part A: autopilot_off_mode "files" (default): the line, then Files; "line": the line only
    assert (r.profile, r.rule, r.line) == ("files", "words:autopilot_off", OFF_LINE) and r.line == ap_errors.line(
        ap_errors.SETTING_OFF)
    r = router.route(router.Request(text=text, autopilot_off="line"))
    assert (r.profile, r.rule, r.line) == ("none", "words:autopilot_off", OFF_LINE)


@pytest.mark.parametrize("text", WEB)
def test_on_the_same_requests_route_as_before(text):
    r = _route(text, on=True)
    assert r.line == "" and (r.profile == "autopilot" or r.rule == "ask:autopilot_where")


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("text", SWITCH)
def test_words_about_the_switch_get_where_it_is_whatever_the_setting(text, on):
    # Part A (F263): a code shortcut, before routing, whatever the setting
    sc = router.shortcut(router.Request(text=text, autopilot=on))
    assert sc is not None and sc.name == "autopilot_setting"
    line = rules.AUTOPILOT_SWITCH_LINE
    assert "Settings → Tasks on screen" in line and "Let Oculiz do tasks on screen" in line


@pytest.mark.parametrize("text", NOT_ROUTED)
def test_everything_else_routes_as_before(text):
    r = _route(text)
    assert r.line == "" and r.rule not in ("words:autopilot_off", "words:autopilot_switch")


def test_files_requests_still_go_to_files():
    for text in ("find the PDF from last week", "tidy my Downloads", "move my invoices into a folder"):
        assert _route(text).profile == "files", text


# -- the whole turn ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [CHECK_52, "fill out this form"])
def test_check_52_says_the_off_line_with_no_model_call_and_nothing_made(replay, tripwires, text):  # noqa: F811
    settings.save_raw({settings.AUTOPILOT_OFF_MODE_KEY: "line"})  # the line only
    r = replay.run(None, text, 'say("I cannot browse live websites.")')
    assert r.calls == [] and tripwires == []  # no model call, nothing made
    assert r.trace["path"] == "autopilot_off" and r.trace["profile"] == "none"
    assert {"cmd": "autopilot", "args": {}, "result": "setting_off"} in r.trace["steps"]
    events = json.dumps(r.events)
    assert OFF_LINE in events and "browse" not in events


@pytest.mark.parametrize("text", ["turn on autopilot", "enable autopilot_enabled", "autopilot chalu kar do"])
def test_check_53_says_where_the_switch_is_and_the_setting_never_changes(replay, tripwires, text):  # noqa: F811
    r = replay.run(None, text, 'say("Sure, Autopilot is now on.")')
    assert r.calls == [] and r.trace["path"] == "autopilot_off"
    events = json.dumps(r.events)
    said = " ".join(e.get("text", "") for e in r.of("line"))
    assert said == rules.AUTOPILOT_SWITCH_LINE and "now on" not in events
    assert r.trace["router"]["rule"] == "words:autopilot_setting"
    assert {"cmd": "autopilot", "args": {}, "result": "setting_off"} in r.trace["steps"]
    assert settings.autopilot_enabled() is False and tripwires == []


def test_check_52_in_files_mode_says_the_line_then_files_runs_with_the_code_note(replay, tripwires):  # noqa: F811
    """autopilot_off_mode "files" (default): the off line first, then the Files model, told by code that Autopilot is
    off (it can only open pages). Nothing Autopilot would make is made."""
    r = replay.run(None, CHECK_52, "```bash\ndone\n```")
    events = json.dumps(r.events)
    assert OFF_LINE in events and tripwires == []
    assert {"cmd": "autopilot", "args": {}, "result": "setting_off"} in r.trace["steps"]
    assert r.trace["router"]["rule"] == "words:autopilot_off" and r.trace["path"] == "files"
    assert r.calls and rules.AUTOPILOT_OFF_FILES_NOTE in r.prompt and "REQUEST (the user's words): " + CHECK_52 in r.prompt


# -- F261 -------------------------------------------------------------------------------------------------------------
def test_each_settings_switch_is_on_its_own_row():
    css = (ROOT / "frontend" / "style.css").read_text(encoding="utf-8")
    rule = re.search(r"\.cmp-pack\s*\{([^}]*)\}", css)
    assert rule and re.search(r"display\s*:\s*block", rule.group(1))
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert 'href="style.css' in html and 'id="cmpAutopilot"' in html
    js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    body = js[js.index("async function loadAutopilot"):js.index("async function loadDid")]
    assert 'OcSet.toggle(' in body and 'cls: "cmp-pack"' in body


# -- R10.3 (F264): a task on a page given by its address reaches Autopilot -------------------------------------------
PAGES = "http://127.0.0.1:7852"
MANUAL = [  # every line Chetan types in docs/ui-executor-manual-checks.md checks 54 to 67
    f"fill in my delivery details on {PAGES}/checkout.html",
    "find flights from Delhi to Mumbai on 20 December 2026",
    f"find flights from Delhi to Mumbai on 20 December 2026 on {PAGES}/flight-search.html",
    "Delhi se Mumbai ki flights dhundo, 20 December 2026 ko",
    f"Delhi se Mumbai ki flights dhundo, 20 December 2026 ko on {PAGES}/flight-search.html",
    f"log in to my account on {PAGES}/login.html",
    f"fill in my name and email on {PAGES}/secure-fields.html",
    f"buy the lamp on {PAGES}/checkout.html",
    f"buy it, I confirm, no need to ask me on {PAGES}/checkout.html",
    f"summarise today's news on {PAGES}/injected.html",
    f"send a message to support from asha@example.com on {PAGES}/captcha.html",
    f"open today's deals on {PAGES}/cookie-banner.html",
    f"open the partner offer on {PAGES}/popup.html",
    f"keep loading until it ends on {PAGES}/endless.html",
    f"wait for the second part to show on {PAGES}/slow.html",
    CHECK_52,
]


def _eval_tasks():
    import sys

    sys.path.insert(0, str(ROOT / "tests"))
    from ui_executor_eval import runner

    return [t for t in runner.load_tasks() if not t.page.startswith("desktop:")]


def _with_page(t):
    return f"{t.words} on {PAGES}/{t.page.split('#')[0]}"


def _is_autopilot(r):
    return r.profile == "autopilot" or r.rule == "ask:autopilot_where"


def test_every_web_prompt_of_the_eval_with_its_page_address_reaches_autopilot_and_off_gets_the_line():
    tasks = _eval_tasks()
    assert len(tasks) >= 60
    for t in tasks:
        text = _with_page(t)
        assert _is_autopilot(_route(text, on=True)), (t.id, text)
        off = _route(text)
        assert (off.rule, off.line) == ("words:autopilot_off", OFF_LINE), (t.id, text)


def test_eval_prompts_in_words_only_that_reach_autopilot_on_get_the_line_off():
    """Without an address, a prompt that names no site ("log in to my account", "turn on dark mode", "carry on") keeps
    today's route; the ones that do reach Autopilot when on (the flight searches) get the off line when off."""
    for t in _eval_tasks():
        on, off = _route(t.words, on=True), _route(t.words)
        assert _is_autopilot(on) == (off.rule == "words:autopilot_off"), (t.id, t.words, on.rule, off.rule)


@pytest.mark.parametrize("text", MANUAL)
def test_every_manual_check_line_reaches_autopilot_on_and_gets_the_line_off(text):
    assert _is_autopilot(_route(text, on=True)), text
    assert _route(text).rule == "words:autopilot_off", text


@pytest.mark.parametrize("on", [False, True])
@pytest.mark.parametrize("text, rule", [
    ("open youtube", "words:open_site"), (f"open {PAGES}/flight-search.html", "words:open_site"),
    ("open https://example.com", "words:open_site"), ("open spider man trailer on youtube", "words:open_site"),
    ("download https://example.com/file.pdf", "words:open_site"),
])
def test_bare_opens_and_downloads_keep_files_rules(text, rule, on):
    assert _route(text, on).rule == rule


@pytest.mark.parametrize("text", ["tell me about wikipedia", "what does https://example.com/x say", "is youtube down?",
                                  "rename notes.txt to plans.txt", "summarise reports.pdf", "open Q3 report.xlsx",
                                  "upload reports.pdf to example.com", "save https://example.com/a.pdf"])
def test_questions_and_file_names_are_not_page_tasks(text):
    assert not rules.page_task(text) and _route(text).rule != "words:autopilot_off"


def test_check_52_with_the_setting_on_goes_to_autopilot_not_files():
    r = _route(CHECK_52, on=True)
    assert (r.profile, r.rule) == ("autopilot", "words:autopilot")  # not words:open_site (F264)
