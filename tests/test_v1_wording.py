"""F57: v1 (Oculiz AI only) shows no bring-your-own-key wording, and a
background job's web search works without a key of the user's.

- No user-facing string offers connecting your own AI or key, except where
  it is shown only with own keys on: on the same line as the frontend's
  `oculizOwnKeys` / `ownKeys` gate, or listed below with the gate that keeps
  it out of v1.
- The router's reasons say nothing about connecting another AI.
- A job's web_search goes to Oculiz AI (x-oculiz-kind: search) with the
  Oculiz sign-in, reads no provider key, and only trusts an answer the
  worker marks as searched. Offline."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import httpx
import pytest

from backend import edition, oculiz_account, router
from backend.agents import jobs
from backend.models import AppContext
from test_v1_oculiz_only import provider_reads, v1  # noqa: F401  (the v1 fixture)

ROOT = Path(__file__).resolve().parents[1]

OWN_AI = re.compile(
    r"connect\s+(ai\b|an ai\b|your own)|own (ai|api) keys?\b|your own ais?\b(?!\s+(picture|photo))|bring your own|"
    r"re-paste|(add|paste) (a|an|its|one|your)( free)?( \w+){0,2} (api )?key\b|api key in setup|your own key|"
    r"own connected keys|uses your \w+ key", re.I)
COMMENT = re.compile(r"^\s*(#|//|\*|/\*)")
GATES = ("oculizOwnKeys", "ownKeys")

# Shown only with own keys on (never in v1), each with the gate that keeps it out.
ALLOWED = {
    ("backend/agents/jobs.py", "The AI key was rejected. Re-paste it"): "jobs._friendly returns _oculiz_only_error first in v1",
    ("backend/ai_catalog.py", "The Connect AI screen is built from this"): "docstring",
    ("backend/chatgpt_account.py", "Sign in with ChatGPT in Settings → Connect AI."): "ChatGPT is an own AI: edition.tool_allowed refuses it in v1",
    ("backend/chatgpt_account.py", "Your ChatGPT sign-in expired. Sign in again in Settings → Connect AI."): "same",
    ("backend/companion/brain.py", "NO_AI = \"Connect an AI in Oculiz first"): "no_model_message says busy or signed out in v1",
    ("backend/companion/brain.py", "Screen questions need Oculiz AI or your own AI key."): "needs a connected Ollama, which v1 never has",
    ("backend/companion/brain.py", "\"Connect AI.\")"): "the same message's last line",
    ("backend/companion/session.py", "isn't connected. You can add it in Oculiz, under Settings, Connect AI."): "v1 answers edition.V1_SWITCH before this",
    ("backend/companion/engine/model_switch.py", "isn't connected. Add its key in Oculiz, under Settings, Connect AI."): "resolve returns edition.V1_SWITCH first without own keys",
    ("frontend/app.js", "Add your own keys under AI."): "the Settings AI-model note; the Connect AI panel it points to is hidden without own keys",
    ("frontend/app.js", 'toggle("Use my own AI keys"'): "the `!d.own_keys_built_in` branch: shown only when a build turns own keys off",
    ("backend/companion/session.py", "# the decide step says \"connect an AI\""): "a comment",
    ("backend/companion/session.py", "Your AI key was rejected. Re-paste it"): "_friendly_error returns edition.busy_message first in v1",
    ("backend/config.py", "own AI keys aren't used."): "v1's refusal to save a key (says keys aren't used)",
    ("backend/hub.py", "Connect an AI in Settings → Connect AI."): "_ask_ai raises edition.busy_message first in v1",
    ("backend/main.py", "using their own API key."): "docstring",
    ("backend/main.py", "own AI keys aren't used."): "v1's 403 for the key routes (says keys aren't used)",
    ("backend/router.py", "No AI tools are connected yet. Add an API key in Setup"): "_none_connected: only with own keys",
    ("backend/router.py", "add its API key in Setup."): "only with own keys; v1 says edition.V1_SWITCH",
    ("frontend/connect.js", "<h4>Add an AI</h4>"): "the Connect AI panel, hidden in v1 (loadEdition)",
    ("frontend/connect.js", "Paste your key"): "the Connect AI panel, hidden in v1 (loadEdition)",
    ("frontend/extras.js", "Connect an AI that can see images (OpenRouter is easiest)"): "the `window.oculizOwnKeys ?` branch on the line above",
    ("frontend/extras.js", "Speaking with OpenAI's voice (uses your OpenAI key)."): "speech.provider() is openai only with an OpenAI key, never in v1",
    ("frontend/index.html", "              Connect AI\n"): "the Connect AI nav item, hidden in v1 (loadEdition)",
    ("frontend/index.html", "<h3>Connect AI</h3>"): "the Connect AI panel, hidden in v1 (loadEdition)",
    ("frontend/index.html", "Bring your own AI: pick it, paste its key"): "the Connect AI panel, hidden in v1 (loadEdition)",
    ("frontend/models.js", "Your own key: your account's models and limits"): "rows for connected own AIs only; v1 connects only Oculiz AI",
    ("frontend/onboarding.js", "Add a free Google Gemini key"): "the boost step: reached only when oculizOwnKeys (goals → ready in v1; boost() returns)",
    ("frontend/onboarding.js", "Paste your key (it starts with AIza…)"): "the same step",
    # Freefall parity (engine/freefall-parity; the user's strategy decision 3, 15 Dec 2026: bring your own keys)
    ("backend/companion/engine/disclosure.py", 'OWN_KEYS_ITEM = ("Where it goes, with your own keys",'):
        "disclosure.as_dict lists it only when edition.own_keys()",
    ("backend/companion/engine/disclosure.py", "You turned on your own AI keys"): "the same item",
}


def sources() -> list[Path]:
    return sorted([*ROOT.glob("frontend/*.js"), *ROOT.glob("frontend/*.html"), *ROOT.glob("backend/**/*.py"),
                   ROOT / "worker" / "src" / "index.js", *ROOT.glob("cloud/**/*.py")])


def test_no_user_facing_string_offers_your_own_ai():
    bad, used = [], set()
    for f in sources():
        rel = f.relative_to(ROOT).as_posix()
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(keepends=True), 1):
            if not OWN_AI.search(line) or COMMENT.match(line) or any(g in line for g in GATES):
                continue
            hit = next((k for k in ALLOWED if k[0] == rel and k[1] in line), None)
            if hit:
                used.add(hit)
            else:
                bad.append(f"{rel}:{i}: {line.strip()[:120]}")
    assert not bad, "own-key wording v1 would show:\n" + "\n".join(bad)
    assert set(ALLOWED) == used, f"stale entries: {set(ALLOWED) - used}"


def test_the_pro_panel_and_onboarding_gate_their_key_wording():
    app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    assert "window.oculizOwnKeys = ownKeys" in app
    pro = app[app.index("async function renderProStatus"):app.index("proUpgradeBtn")]
    assert "${ownKeys ? ' Your own connected keys" in pro and "${ownKeys ? 'Bring your own key" in pro
    ob = (ROOT / "frontend" / "onboarding.js").read_text(encoding="utf-8")
    assert 'onboarded: true }, ownKeys() ? "boost" : "ready")' in ob
    assert "function boost() {\n    if (!ownKeys()) return;" in ob


def test_the_worker_and_cloud_limits_name_no_own_ai():
    for rel in ("worker/src/index.js", "cloud/ai.py", "cloud/proxy.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "Connect AI" not in src and "own API key" not in src, rel


def test_router_reasons_in_v1_never_mention_connecting(v1, monkeypatch):  # noqa: F811
    d = router.rule_based_route("write a cover letter for me", AppContext(), ["oculiz_ai"])
    assert "connected" not in d.reason and "key" not in d.reason.lower()
    monkeypatch.setattr(oculiz_account, "signed_in", lambda: False)
    d = router.rule_based_route("write a cover letter for me", AppContext(), [])
    assert d.reason == "Sign in to Oculiz to use Oculiz AI."
    monkeypatch.setattr(oculiz_account, "signed_in", lambda: True)
    assert router.rule_based_route("hi", AppContext(), []).reason == edition.BUSY


# -- web search through Oculiz AI --------------------------------------------------------------
class Server:
    """Oculiz AI's /ai/v1/chat/completions, as the search route answers."""

    def __init__(self, searched: bool = True, status: int = 200):
        self.searched, self.status, self.calls = searched, status, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        body = {"choices": [{"message": {"role": "assistant", "content": "Q3 revenue was $4.2B.",
                                         "annotations": [{"type": "url_citation", "url_citation": {"url": "https://ex.test/q3"}}]}}]}
        headers = {"x-oculiz-search": "web"} if self.searched else {}
        return httpx.Response(self.status, json=body, headers=headers)


@pytest.fixture
def server(v1, monkeypatch):  # noqa: F811
    srv = Server()
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(srv), **kw))
    monkeypatch.setattr(oculiz_account, "get_token", lambda: "oculiz-session")
    monkeypatch.setenv("OCULIZ_SERVER_URL", "https://oculiz.test")
    return srv


def test_job_web_search_works_without_a_user_key(server, v1):  # noqa: F811
    provider, _ = asyncio.run(jobs.pick_model())
    assert provider == "oculiz_ai"
    out = asyncio.run(jobs._web_search(provider, "q3 results"))
    assert out == "Q3 revenue was $4.2B.\n\nSources:\nhttps://ex.test/q3"
    [req] = server.calls
    assert str(req.url) == "https://oculiz.test/ai/v1/chat/completions"
    assert req.headers["x-oculiz-kind"] == "search" and req.headers["authorization"] == "Bearer oculiz-session"
    body = json.loads(req.content)
    assert "q3 results" in body["messages"][0]["content"] and "plugins" not in body  # the worker adds the plugin
    assert provider_reads(v1) == []  # no provider key read


@pytest.mark.parametrize("searched,status", [(False, 200), (True, 503)])
def test_an_answer_not_marked_as_searched_is_not_used(server, searched, status):
    server.searched, server.status = searched, status
    out = asyncio.run(jobs._web_search("oculiz_ai", "q3 results"))
    assert out == jobs.SEARCH_UNAVAILABLE and "Q3" not in out


def test_signed_out_search_calls_nothing(server, monkeypatch):
    monkeypatch.setattr(oculiz_account, "get_token", lambda: None)
    assert asyncio.run(jobs._web_search("oculiz_ai", "x")) == jobs.SEARCH_UNAVAILABLE and server.calls == []


def bundle() -> list[Path]:
    """Every text file the app ships as its UI: all of frontend/ (tauri.conf.json's frontendDist), subfolders,
    stylesheets (content: "…" is shown) and data files included."""
    conf = json.loads((ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    dist = (ROOT / "src-tauri" / conf["build"]["frontendDist"]).resolve()
    assert dist == (ROOT / "frontend").resolve()
    text = {".js", ".mjs", ".html", ".css", ".json", ".txt", ".svg", ".md"}
    return sorted(p for p in dist.rglob("*") if p.is_file() and p.suffix.lower() in text)


def test_the_ui_bundle_offers_no_own_ai_anywhere():
    """F57, phase 7.2: the same check over the whole UI bundle, not only frontend/*.js and *.html."""
    scanned = {f.relative_to(ROOT).as_posix() for f in sources()}
    bad = []
    for f in bundle():
        rel = f.relative_to(ROOT).as_posix()
        if rel in scanned:
            continue  # test_no_user_facing_string_offers_your_own_ai covers it, with its gates
        for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if OWN_AI.search(line) and not COMMENT.match(line):
                bad.append(f"{rel}:{i}: {line.strip()[:120]}")
    assert not bad, "own-key wording in the UI bundle:\n" + "\n".join(bad)
    assert any(f.suffix == ".css" for f in bundle()) and any("/" in f.relative_to(ROOT / "frontend").as_posix()
                                                              for f in bundle())
