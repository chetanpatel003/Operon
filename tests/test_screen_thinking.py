"""F49: a thinking level for Gemini on screen turns, off by default.

Off (the default), every call is sent exactly as before. On (none, low,
medium or high), it reaches Gemini only on calls with a screenshot: the
Oculiz AI client sends it as a header the worker passes on as
reasoning_effort; the app's own Gemini client sends it through Gemini's
OpenAI-compatible endpoint. Offline: no call leaves the machine."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from backend import settings
from backend.clients import gemini_client, oculiz_ai_client, thinking

ROOT = Path(__file__).resolve().parents[1]
IMG = "aGVsbG8="  # any base64


def test_it_is_off_by_default():
    assert settings._DEFAULTS["screen_thinking"] == ""
    assert thinking.screen_level() == ""


@pytest.mark.parametrize("value,want", [("low", "low"), ("NONE", "none"), ("high", "high"), ("lots", ""), ("", "")])
def test_only_known_levels_count(value, want):
    settings.save_raw({"screen_thinking": value})
    assert thinking.screen_level() == want


# -- Oculiz AI: a header, screen turns only ---------------------------------------------------
class _Raw:
    headers = {"x-oculiz-model-key": "gemini-flash-lite", "x-oculiz-credits": "1"}

    def parse(self):
        async def gen():
            yield NS(usage=None, choices=[NS(delta=NS(content="ok"))])

        return gen()


def _oculiz_headers(monkeypatch, image) -> dict:
    import openai

    from backend import oculiz_account

    seen = {}

    class FakeOpenAI:
        def __init__(self, api_key, base_url, default_headers, http_client=None):
            seen.update(default_headers)
            self.chat = NS(completions=NS(with_raw_response=NS(create=self._create)))

        async def _create(self, **kw):
            return _Raw()

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(oculiz_account, "signed_in", lambda: True)
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "t")
    monkeypatch.setattr(oculiz_account, "server_url", lambda: "https://example.invalid")

    async def go():
        c = oculiz_ai_client.OculizAIClient()
        return [x async for x in c.complete("gemini-flash-lite", [{"role": "user", "content": "hi"}],
                                           image_b64=IMG if image else None)]

    assert asyncio.run(go()) == ["ok"]
    return seen


def test_oculiz_ai_sends_no_header_when_off(monkeypatch):
    assert "x-oculiz-screen-thinking" not in _oculiz_headers(monkeypatch, image=True)


def test_oculiz_ai_sends_the_level_on_screen_turns_only(monkeypatch):
    settings.save_raw({"screen_thinking": "low"})
    assert _oculiz_headers(monkeypatch, image=True)["x-oculiz-screen-thinking"] == "low"
    assert "x-oculiz-screen-thinking" not in _oculiz_headers(monkeypatch, image=False)


# -- the app's own Gemini client -----------------------------------------------------------
def _gemini_path(monkeypatch, image) -> dict:
    """Which way a call went: {"compat": kwargs} or {"sdk": True}."""
    import google.generativeai as genai
    import openai

    from backend import config

    seen: dict = {}
    monkeypatch.setattr(config, "get_key", lambda name: "k")

    class FakeOpenAI:
        def __init__(self, api_key, base_url):
            seen["base_url"] = base_url
            self.chat = NS(completions=NS(create=self._create))

        async def _create(self, **kw):
            seen["compat"] = kw

            async def gen():
                yield NS(usage=None, choices=[NS(delta=NS(content="ok"))])

            return gen()

    class FakeModel:
        def __init__(self, model_name, system_instruction):
            pass

        async def generate_content_async(self, contents, stream):
            seen["sdk"] = True

            async def gen():
                yield NS(usage_metadata=None, text="ok")

            return gen()

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(genai, "configure", lambda api_key: None)
    monkeypatch.setattr(genai, "GenerativeModel", FakeModel)

    async def go():
        c = gemini_client.GeminiClient()
        return [x async for x in c.complete("gemini-flash-latest", [{"role": "user", "content": "hi"}],
                                           image_b64=IMG if image else None)]

    assert asyncio.run(go()) == ["ok"]
    return seen


def test_the_gemini_client_is_unchanged_when_off(monkeypatch):
    assert _gemini_path(monkeypatch, image=True) == {"sdk": True}


def test_the_gemini_client_sends_the_level_on_screen_turns(monkeypatch):
    settings.save_raw({"screen_thinking": "none"})
    seen = _gemini_path(monkeypatch, image=True)
    assert seen["compat"]["reasoning_effort"] == "none" and seen["base_url"] == gemini_client.GEMINI_COMPAT
    content = seen["compat"]["messages"][-1]["content"]
    assert content[0] == {"type": "text", "text": "hi"} and content[1]["image_url"]["url"].endswith(IMG)
    assert _gemini_path(monkeypatch, image=False) == {"sdk": True}  # text turns: as before


# -- the worker -------------------------------------------------------------------------------
NODE = r"""
const src = require("fs").readFileSync(process.argv[2], "utf8");
const pick = (name) => { const i = src.indexOf(name); let d = 0, j = src.indexOf("{", i);
  for (let k = j; k < src.length; k++) { if (src[k] === "{") d++; if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } };
const code = [src.match(/const THINKING_LEVELS = .*;/)[0], pick("function hasImage"), pick("function screenThinking"),
              "const GEMINI = 'g';", pick("async function callGemini")].join("\n");
const sent = [];
globalThis.fetch = async (url, init) => { sent.push(JSON.parse(init.body)); return {}; };
const f = new Function("fetch", code + "\nreturn { screenThinking, callGemini };")(globalThis.fetch);
const img = { messages: [{ role: "user", content: [{ type: "image_url", image_url: { url: "x" } }] }] };
const txt = { messages: [{ role: "user", content: "hi" }] };
const req = (h) => ({ headers: { get: (k) => (h || {})[k] || null } });
const out = {
  off: f.screenThinking({}, req(), img),
  header: f.screenThinking({}, req({ "x-oculiz-screen-thinking": "low" }), img),
  textTurn: f.screenThinking({}, req({ "x-oculiz-screen-thinking": "low" }), txt),
  varDefault: f.screenThinking({ GEMINI_SCREEN_THINKING: "none" }, req(), img),
  junk: f.screenThinking({}, req({ "x-oculiz-screen-thinking": "lots" }), img),
};
(async () => {
  await f.callGemini({}, "m", img, "");
  await f.callGemini({}, "m", img, "low");
  out.bodies = sent.map((b) => b.reasoning_effort === undefined ? "absent" : b.reasoning_effort);
  console.log(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
def test_the_worker_passes_the_level_to_gemini_on_screen_turns_only(tmp_path):
    h = tmp_path / "h.js"
    h.write_text(NODE, encoding="utf-8")
    out = subprocess.run(["node", str(h), str(ROOT / "worker" / "src" / "index.js")],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert (got["off"], got["header"], got["textTurn"], got["varDefault"], got["junk"]) == ("", "low", "", "none", "")
    assert got["bodies"] == ["absent", "low"]  # off: the body is exactly as before


def test_the_worker_var_is_unset_by_default():
    toml = (ROOT / "worker" / "wrangler.toml").read_text(encoding="utf-8")
    assert not re.search(r"^\s*GEMINI_SCREEN_THINKING\s*=", toml, re.M)


def test_the_eval_can_set_it_for_a_live_run():
    src = (ROOT / "tests" / "guide_eval.py").read_text(encoding="utf-8")
    assert '"--screen-thinking"' in src and 'save_raw({"screen_thinking": screen_thinking})' in src
