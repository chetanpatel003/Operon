"""PR I: the debug trace (companion/debug_trace.py): a second local file that keeps everything, for the dashboard.
Each event type, 0600 and the 7-day prune, off writes nothing, secrets and secure values never in it, the release
gate. Temp data folders only (conftest)."""

from __future__ import annotations

import base64
import io
import json
import os
import stat
import subprocess
import time
from pathlib import Path

import pytest

from backend.companion import debug_trace as D
from backend.companion import trace

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def allowed(monkeypatch):
    """Writing is allowed in this test; the setting is still the shipped default (off)."""
    monkeypatch.setattr(D, "TESTING_ALLOWED", True)
    D._reset_for_tests()
    yield
    trace.flush()
    D._reset_for_tests()


@pytest.fixture
def on(allowed):
    """The Settings row's click turned it on (it ships off, Chetan 16 Dec 2026)."""
    D.set_enabled(True)
    yield


def lines():
    trace.flush()
    p = D.log_path()
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def jpeg_b64(w=1600, h=1000):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode()


class Turn:
    class task:
        id = "t-123"


def _client():
    from backend.clients.base import ModelClient

    class Fake(ModelClient):
        provider_name = "fake"
        kind = "intent"

        async def complete(self, model, messages, system=None, image_b64=None, images_b64=None, max_tokens=None):
            self.usage, self.credits_used, self.answered_by = {"input": 50, "output": 3}, 1.0, "gemini-x"
            yield '{"lane": '
            yield '"answer"}'
    return Fake()


async def _one_turn(words="play lofi on youtube", secure_value=None):
    D.begin_turn("r1", Turn(), words, "typed")
    D.front("r1", {"app": "Google Chrome", "window_title": "YouTube - lofi"})
    c = _client()
    img = jpeg_b64()
    msgs = [{"role": "user", "content": [{"type": "text", "text": "TASK: " + words},
                                         {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + img}}]}]
    async for _ in c.complete("gemini-flash", msgs, system="You pick the lane.", images_b64=[img]):
        pass
    tgt = {"role": "textbox", "name": "Password", "password": True} if secure_value else {"role": "button",
                                                                                          "name": "Play"}
    D.step(n=1, command=f'type @3 "{secure_value}"' if secure_value else "click @2", target=tgt, tier="reversible",
           gate={"row": "in_scope"}, result="done", phases={"observe": 12, "decide": 800})
    D.said("Playing lofi on YouTube.")
    D.card("c1", {"type": "confirm", "summary": "Open youtube.com?", "choices": ["Confirm", "Cancel"]})
    D.card_answer("c1", "confirm")
    D.end("r1", "answered", 950)


async def test_each_event_type_is_written_with_its_fields(on):
    await _one_turn()
    got = lines()
    types = [x["type"] for x in got]
    assert types == ["turn", "model_call", "step", "said", "said", "end"]
    for x in got:
        assert x["request_id"] == "r1" and x["task_id"] == "t-123" and x["ts"] and "ms" in x
    turn, call, st, said, card, end = got
    assert turn["words"] == "play lofi on youtube" and turn["input"] == "typed"
    assert turn["front_app"] == "Google Chrome" and turn["front_title"] == "YouTube - lofi"
    assert call["stage"] == "intent" and call["model"] == "gemini-flash" and call["answered_by"] == "gemini-x"
    assert call["system"] == "You pick the lane." and call["reply"] == '{"lane": "answer"}'
    assert call["messages"][0]["content"][0]["text"] == "TASK: play lofi on youtube"
    assert call["messages"][0]["content"][1] == {"image": "r1-1.jpg"} and call["messages"][1] == {"image": "r1-2.jpg"}
    assert call["tokens"] == {"input": 50, "output": 3} and call["cost"] == 1.0 and call["outcome"] == "answered"
    assert isinstance(call["ms"], int) and isinstance(call["first_token_ms"], int)
    assert st["command"] == "click @2" and st["target"] == {"role": "button", "name": "Play"}
    assert st["tier"] == "reversible" and st["gate"] == {"row": "in_scope"} and st["phases"]["decide"] == 800
    assert said["text"] == "Playing lofi on YouTube."
    assert "Open youtube.com?" in card["card"] and card["answer"] == "confirm"
    assert end["outcome"] == "answered" and end["latency_ms"] == 950


async def test_images_are_saved_at_768_px_and_everything_is_user_only(on):
    from PIL import Image

    await _one_turn()
    lines()
    p = D.images_dir() / "r1-1.jpg"
    assert p.exists() and max(Image.open(p).size) == 768
    for f in (D.log_path(), p):
        assert stat.S_IMODE(os.stat(f).st_mode) == 0o600, f


async def test_lines_and_images_older_than_7_days_are_pruned(on):
    await _one_turn()
    lines()
    old = time.time() - 8 * 86400
    stale = {"type": "said", "ts": time.strftime("%Y-%m-%dT%H:%M:%S.000%z", time.localtime(old)), "text": "old"}
    with open(D.log_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(stale) + "\n")
    img = D.images_dir() / "r1-1.jpg"
    os.utime(img, (old, old))
    D.prune()
    got = lines()
    assert all(x.get("text") != "old" for x in got) and len(got) == 6
    assert not img.exists() and (D.images_dir() / "r1-2.jpg").exists()
    assert stat.S_IMODE(os.stat(D.log_path()).st_mode) == 0o600


async def test_off_writes_nothing(on, monkeypatch):
    from backend import settings

    D.set_enabled(False)
    assert settings.load().get(D.SETTING) is False and not D.enabled()
    await _one_turn()
    assert not D.log_path().exists() and not D.images_dir().exists()
    D.set_enabled(True)
    assert D.enabled()


def test_the_default_is_off_and_the_generic_save_cannot_change_it(allowed):
    """Chetan, 16 Dec 2026: off by default, so testers' builds record nothing extra; only the Settings row's click
    turns it on."""
    from backend import settings

    assert D.DEFAULT_ON is False
    assert D.enabled() is D.DEFAULT_ON
    settings.save({D.SETTING: False})  # the generic save (Settings' other fields) drops it: only the row's click
    assert D.enabled() is D.DEFAULT_ON


async def test_secrets_and_secure_values_never_reach_the_file(on, monkeypatch):
    from backend import security

    monkeypatch.setenv("OCULIZ_API_TOKEN", "launch-token-ABCDEFGH12345678")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret-value-0987654321")
    words = ("open https://x.test/?token=tok-SHOULD-GO&ticket=tik-SHOULD-GO with key sk-or-v1-abcdefghijklmnopqrstu "
             "and AIzaSyA1234567890abcdefghijklmnopqrstu and Bearer eyJhbGciOiJIUzI1NiJ9.abc "
             "launch-token-ABCDEFGH12345678 gemini-secret-value-0987654321")
    assert security.token() == "launch-token-ABCDEFGH12345678"
    await _one_turn(words=words, secure_value="hunter2-my-password")
    text = D.log_path().read_text(encoding="utf-8") if lines() else ""
    for secret in ("tok-SHOULD-GO", "tik-SHOULD-GO", "sk-or-v1-abcdefghijklmnopqrstu", "AIzaSyA1234567890abcdefghij",
                   "eyJhbGciOiJIUzI1NiJ9", "launch-token-ABCDEFGH12345678", "gemini-secret-value-0987654321",
                   "hunter2-my-password"):
        assert secret not in text, secret
    st = next(x for x in lines() if x["type"] == "step")
    assert st["command"] == 'type @3 "[secure field]"' and st["target"]["value"] == "[secure field]"


async def test_a_turn_trace_step_and_an_autopilot_step_reach_it(on):
    """The hooks: trace.Trace.step (Guide, Files, the terminal) when the turn's trace is submitted, and the Autopilot
    loop's own step with the full command text."""
    from backend.companion.autopilot.types import Command, CommandKind
    from tests.ui_executor.uix_loop_helpers import ScriptDecider, form_driver, make

    D.begin_turn("r2", None, 'type "Delhi" in From', "voice")
    tr = trace.Trace("r2", "companion", True)
    tr.step("set_value", {"text": "Delhi"}, "done", control={"kind": "edit", "name": "From"}, tier="reversible")
    tr.submit()
    d = form_driver()
    ap, *_ = make(d, ScriptDecider(['type @1 "Delhi"', 'done "Typed."']), goal='type "Delhi" in From')
    await ap.run()
    D.end("r2", "answered", 10)
    got = [x for x in lines() if x["request_id"] == "r2"]
    steps = [x for x in got if x["type"] == "step"]
    assert any(s["command"] == 'set_value {"text": "Delhi"}' and s["target"]["name"] == "From" for s in steps)
    assert any(s["command"] == 'type @1 "Delhi"' and s["target"]["role"] == "textbox" for s in steps)
    assert got[0]["type"] == "turn" and got[0]["input"] == "voice"
    assert Command(CommandKind.CLICK, ref=1)  # the contract is unchanged


def test_the_client_hook_keeps_each_clients_signature():
    import inspect

    from backend.clients.openrouter_client import OpenRouterClient

    assert "max_tokens" in inspect.signature(OpenRouterClient.__new__(OpenRouterClient).complete).parameters


# -- the release gate ---------------------------------------------------------------------------------------------------
def test_release_gate_the_debug_log_is_off_in_every_release_that_has_it():
    """docs/files-terminal-manual-checks.md, Release gates 3: DEFAULT_ON must be False in a v* release. The tags from
    before the rebuild (v0.1.0, v0.10.8) have no debug log; every tag whose tree has it, and HEAD when HEAD is tagged,
    must ship it off."""
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)

    tags = git("tag", "-l", "v*")
    if tags.returncode != 0:
        pytest.skip("no git here")
    rel = "backend/companion/debug_trace.py"
    for tag in tags.stdout.split():
        src = git("show", f"{tag}:{rel}")
        if src.returncode == 0:  # this release has the debug log
            assert "\nDEFAULT_ON = False" in src.stdout, f"{tag} ships the debug log on (release gate 3)"
    head_tags = git("tag", "--points-at", "HEAD", "-l", "v*").stdout.split()
    if head_tags:
        assert D.DEFAULT_ON is False, f"HEAD is tagged {head_tags}: debug_trace.DEFAULT_ON must be False"


def test_no_release_path_names_the_debug_log():
    """Like the keychain test switch: only the companion's own code, its Settings row and tests may name it; never
    the build scripts, the PyInstaller spec, the run scripts, the shell or CI."""
    paths = ["Oculiz_MacOS", "build_exe.ps1", "run.sh", "run.ps1", "oculiz-backend.spec", "src-tauri/src",
             "src-tauri/tauri.conf.json", ".github", "scripts"]
    out = subprocess.run(["git", "grep", "-l", "-i", "-E", r"debug_trace|DEBUG_TRACE|companion-debug", "--", *paths],
                         cwd=ROOT, capture_output=True, text=True)
    if out.returncode not in (0, 1):
        pytest.skip("no git here")
    assert out.stdout.strip() == "", out.stdout


def test_heard_records_what_the_speech_to_text_made_of_a_voice_turn(on):
    D.begin_turn("r-voice", Turn(), "", "voice")
    D.heard("open gmail", clear=True, audio_s=1.84, peak=0.0731, hints=12, ms=640, request_id="r-voice")
    got = [x for x in lines() if x["type"] == "heard"]
    assert len(got) == 1
    h = got[0]
    assert h["text"] == "open gmail" and h["clear"] is True and h["audio_s"] == 1.84 and h["peak"] == 0.0731
    assert h["hint_terms"] == 12 and h["ms"] == 640 and h["request_id"] == "r-voice"


def test_heard_writes_nothing_while_the_debug_log_is_off(allowed):
    D.heard("open gmail", clear=True, audio_s=1.0, peak=0.1, hints=0, ms=1, request_id="r-off")
    assert not [x for x in lines() if x["type"] == "heard"]
