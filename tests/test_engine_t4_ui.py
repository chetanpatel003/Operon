"""T4: the engine in the app. The companion's entry (legacy flag off by default), "What leaves your computer" before
anything is sent, the dry-run plan card, the Settings rows (a click only), the doctor (app and CLI), Esc, and the
frontend's pieces. Fakes only: no real driver, no model, no window."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backend import settings
from backend.companion.autopilot.types import Lane
from backend.companion.engine import config as engine_config, doctor, entry, modes
from backend.companion.engine.loop import DONE, PLANNED
from backend.companion.engine.modes import Mode
from backend.companion.engine.planner import ScriptedPlanner
from tests.engine_fakes import mail_driver
from tests.test_desktop_driver import Turn
from tests.conftest import TEST_TOKEN

ROOT = Path(__file__).resolve().parents[1]


class Inp:
    def __init__(self, **kw):
        self.mode, self.continue_guide, self.do_it, self.skill, self.look = "", False, False, None, False
        self.__dict__.update(kw)


def _turn(answer="dismiss"):
    t = Turn()
    t.tinfo, t.answer, t.turn_id = {}, answer, "t1"
    return t


@pytest.fixture
def fakes(monkeypatch):
    made = {"drivers": 0, "planners": []}
    d = mail_driver()

    async def driver_factory(turn, mode):
        made["drivers"] += 1
        return d

    def planner_factory():
        p = ScriptedPlanner(['step "Write to Sam"\nclick @1\ntype @1 "sam@example.com"\nclick @3\n'])
        made["planners"].append(p)
        return p

    monkeypatch.setattr(entry, "DRIVER_FACTORY", driver_factory)
    monkeypatch.setattr(entry, "PLANNER_FACTORY", planner_factory)
    monkeypatch.setattr(entry, "QUICK_FACTORY", lambda: None)
    made["driver"] = d
    return made


# -- the legacy flag (EN-6) ---------------------------------------------------------------------------------------------

@pytest.mark.engine_routing
def test_the_engine_takes_a_new_request_by_default():
    assert engine_config.legacy_on() is False
    assert entry.takes(Turn(), Inp()) is True


@pytest.mark.engine_routing
@pytest.mark.parametrize("kw", [{"mode": "present"}, {"continue_guide": True}, {"do_it": True}, {"skill": "x"},
                                {"look": True}])
def test_guide_steps_present_skills_and_look_now_stay_with_the_old_code(kw):
    assert entry.takes(Turn(), Inp(**kw)) is False


@pytest.mark.engine_routing
def test_the_legacy_flag_parks_the_engine():
    engine_config.set_legacy(True)
    assert engine_config.legacy_on() and entry.takes(Turn(), Inp()) is False


def test_the_suite_runs_the_old_companion_with_the_legacy_flag_on():
    assert engine_config.legacy_on() is True and entry.takes(Turn(), Inp()) is False


def test_engine_keys_are_not_generic_settings():
    for k in (engine_config.LEGACY_KEY, engine_config.DISCLOSURE_KEY):
        assert k not in settings._DEFAULTS


@pytest.mark.engine_routing
async def test_session_hands_a_typed_request_to_the_engine(monkeypatch):
    from backend.companion import session

    seen = []

    async def fake_run(turn, host, words):
        seen.append(words)

    monkeypatch.setattr(entry, "run", fake_run)
    src = Path(session.__file__).read_text(encoding="utf-8")
    assert "engine_entry.takes(turn, inp)" in src and "await engine_entry.run(turn, HOST, user_text)" in src
    # the hook sits after the shortcuts (stop, undo) and before the old router
    assert src.index("await _shortcuts(turn, inp") < src.index("engine_entry.takes") < src.index("router.route(req)")


# -- What leaves your computer, before anything is sent (EN-5) ----------------------------------------------------------

@pytest.mark.engine_routing
async def test_nothing_is_sent_before_the_disclosure_is_read(fakes):
    t = _turn()
    res = await entry.run(t, None, "email sam")
    assert res is None and fakes["drivers"] == 0 and fakes["planners"] == []  # no look, no frame, no model call
    assert any(entry.DISCLOSURE_LINE in json.dumps(e) for e in t.events)


@pytest.mark.engine_routing
async def test_after_the_disclosure_a_fresh_profile_dry_runs_and_shows_the_plan_card(fakes):
    engine_config.set_disclosure_seen()
    t = _turn()
    res = await entry.run(t, None, "email sam@example.com")
    assert res.outcome == PLANNED and res.mode == Mode.DRY_RUN
    assert not any(c[0] == "act" for c in fakes["driver"].calls)
    card = [e for e in t.events if e.get("type") == "confirm" and e.get("kind") == "engine_plan"]
    # Jarvis: hands never answered yet, so the card offers "Do it for me" (the user's click grants it), then Close
    assert card and card[0]["lines"][0] == "Write to Sam" and card[0]["choices"] == [
        {"answer": "do_it", "label": "Do it for me"}, {"answer": "dismiss", "label": "Close"}]
    assert t.tr.rec["path"] == "engine" and t.tinfo["engine"]["mode"] == "dry_run"


@pytest.mark.engine_routing
async def test_a_plain_answer_in_dry_run_is_said_not_a_plan(monkeypatch, fakes):
    engine_config.set_disclosure_seen()
    monkeypatch.setattr(entry, "PLANNER_FACTORY", lambda: ScriptedPlanner(['done "It is 4 pm."\n']))
    t = _turn()
    res = await entry.run(t, None, "what time is it")
    assert res.outcome == DONE and res.line == "It is 4 pm."
    assert not any(e.get("kind") == "engine_plan" for e in t.events)


def test_disclosure_names_what_is_sent_and_where():
    from backend.companion.engine import disclosure

    d = disclosure.as_dict()
    text = json.dumps(d).lower()
    for must in ("request", "picture", "free models never see", "esc twice", "password", "never saved"):
        assert must in text, must


# -- Settings rows: a click only ---------------------------------------------------------------------------------------

def _client(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app

    monkeypatch.setenv("OCULIZ_SETTINGS_KEY", "k-settings")
    return TestClient(app, base_url="http://127.0.0.1:7842")


def test_engine_settings_need_the_settings_windows_key(monkeypatch):
    c = _client(monkeypatch)
    h = {"X-Oculiz-Token": TEST_TOKEN}
    for method, path, body in [("get", "/api/companion/engine/settings", None),
                               ("post", "/api/companion/engine/settings", {"id": "consent_drive", "on": True}),
                               ("post", "/api/companion/engine/disclosure", {}),
                               ("get", "/api/companion/engine/doctor", None)]:
        r = getattr(c, method)(path, headers=h, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, path
    assert modes.consented(Mode.DRIVE) is False and engine_config.disclosure_seen() is False


def test_engine_settings_rows_change_only_through_their_route(monkeypatch):
    c = _client(monkeypatch)
    h = {"X-Oculiz-Token": TEST_TOKEN, "X-Oculiz-Settings-Key": "k-settings"}
    r = c.get("/api/companion/engine/settings", headers=h).json()
    assert r["effective"] == "dry_run" and r["consent"] == {"background": False, "drive": False}
    assert r["disclosure_seen"] is False and r["disclosure"]["title"] == "What leaves your computer"
    # the generic save can't switch anything on
    settings.save({"engine_drive_allowed": True, "engine_mode": "drive", "companion_legacy": True})
    assert modes.effective() == Mode.DRY_RUN and engine_config.legacy_on() is True  # (suite forces legacy on)
    assert settings.load().get("engine_drive_allowed") is not True
    c.post("/api/companion/engine/settings", headers=h, json={"id": "consent_drive", "on": True})
    r = c.post("/api/companion/engine/settings", headers=h, json={"id": "mode", "value": "drive"}).json()
    assert r["effective"] == "drive"
    r = c.post("/api/companion/engine/settings", headers=h, json={"id": "mode", "value": "nonsense"}).json()
    assert r["ok"] is False
    assert c.post("/api/companion/engine/disclosure", headers=h).json()["disclosure_seen"] is True


# -- doctor ------------------------------------------------------------------------------------------------------------

def test_doctor_is_plain_english_and_read_only(monkeypatch):
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    r = doctor.run()
    names = [c["check"] for c in r["checks"]]
    assert "drivers" in names and "oculiz_ai" in names and "mode" in names and "disclosure" in names
    txt = doctor.text(r)
    assert txt.startswith("Oculiz engine doctor") and "Mode: dry run" in txt


def test_doctor_says_how_to_grant_a_missing_permission(monkeypatch):
    class P:
        name = "mac"

        def health(self):
            return {"accessibility": False, "screen_recording": True}

    from backend.companion import platform

    monkeypatch.setattr(platform, "get", lambda: P())
    rows = {c["check"]: c for c in doctor.permissions()}
    assert rows["accessibility"]["ok"] is False and "Privacy & Security → Accessibility" in rows["accessibility"]["line"]
    assert "After an update" in rows["accessibility"]["line"] and rows["screen_recording"]["ok"] is True


def test_doctor_route_in_the_app(monkeypatch):
    monkeypatch.setenv("OCULIZ_FAKE_BRAIN", "1")
    c = _client(monkeypatch)
    r = c.get("/api/companion/engine/doctor", headers={"X-Oculiz-Token": TEST_TOKEN,
                                                        "X-Oculiz-Settings-Key": "k-settings"})
    assert r.status_code == 200 and "Oculiz engine doctor" in r.json()["text"]


def test_doctor_from_the_command_line(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "OCULIZ_DATA_DIR": str(tmp_path), "OCULIZ_FAKE_BRAIN": "1",
           "OCULIZ_TEST_NO_KEYCHAIN": "1", "OCULIZ_TEST_MUTE": "1", "HOME": str(tmp_path)}
    r = subprocess.run([sys.executable, "run_server.py", "--doctor"], cwd=ROOT, capture_output=True, text=True,
                       timeout=60, env=env)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("Oculiz engine doctor") and "Mode: dry run" in r.stdout


# -- Esc ----------------------------------------------------------------------------------------------------------------

async def test_escape_route_twice_stops_the_running_engine(monkeypatch):
    from backend.companion.engine.loop import Engine
    from tests.engine_fakes import RecHost

    eng = Engine(goal="x", driver=mail_driver(), planner=ScriptedPlanner([]), host=RecHost())
    monkeypatch.setattr(entry, "RUNNING", eng)
    c = _client(monkeypatch)
    h = {"X-Oculiz-Token": TEST_TOKEN}
    assert c.post("/api/companion/engine/escape", headers=h).json() == {"stopped": False}
    assert c.post("/api/companion/engine/escape", headers=h).json() == {"stopped": True}
    assert eng.stopped() and eng.kill.reason == "escape_twice"


def test_escape_with_nothing_running_is_harmless():
    assert entry.escape() is False and entry.stop() is False


# -- the frontend's pieces ---------------------------------------------------------------------------------------------

@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_plan_card_has_one_close_button_and_enter_or_esc_closes_it(tmp_path):
    js = r"""
const C = require(process.argv[2]);
const mk = (tag) => ({ tag, children: [], className: "", textContent: "", hidden: false, attrs: {},
  appendChild(c) { this.children.push(c); return c; }, setAttribute(k, v) { this.attrs[k] = v; },
  addEventListener() {} });
const doc = { createElement: mk };
const card = C.build(doc, { kind: "engine_plan", summary: "Dry run: what I would do", lines: ["a", "b"],
  choices: [{ answer: "dismiss", label: "Close" }] }, { confirm() {}, cancel() {}, answer() {} });
const flat = (n) => [n, ...n.children.flatMap(flat)];
const buttons = flat(card.el).filter((n) => n.tag === "button").map((b) => b.textContent);
const hint = flat(card.el).find((n) => n.className === "cc-hint").textContent;
console.log(JSON.stringify({ buttons, hint, enter: C.keyAnswer("Enter", "engine_plan"),
  esc: C.keyAnswer("Escape", "engine_plan") }));
"""
    h = tmp_path / "c.js"
    h.write_text(js, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "frontend" / "confirm-card.js")], capture_output=True, text=True,
                         timeout=30)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout)
    assert r["buttons"] == ["Close"] and "nothing was clicked" in r["hint"]
    assert r["enter"] == "dismiss" and r["esc"] == "dismiss"


def test_settings_page_and_overlay_wiring():
    app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    comp = (ROOT / "frontend" / "companion.js").read_text(encoding="utf-8")
    extras = (ROOT / "frontend" / "extras.js").read_text(encoding="utf-8")
    assert 'id="cmpEngine"' in html and "async function loadEngine()" in app and "\n  loadEngine();\n" in app
    assert "innerHTML" not in app[app.index("async function loadEngine()"):app.index("// PR I: the debug log")]
    assert '"/api/companion/engine/escape"' in comp
    assert "After an update, macOS may need these again" in extras and '"microphone"' in extras
