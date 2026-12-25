"""Bug 48: a language the listening server refuses affected everything: it answers 503, and the app then put the whole
server aside for a minute. A refusal is about that language only: its audio goes to Whisper, and the server stays in
use for the rest. A language the server is known not to take never fails first. Fakes only: no network, no model."""

from __future__ import annotations

import pytest

from backend import settings
from backend.companion import hearing, session
from backend.voice import cloud_stt
from test_cloud_listen import CLIP, Resp, net, sent, user, whisper  # noqa: F401 (fixtures)

OK = Resp(200, {"text": "heard by the server", "confidence": 0.9})
NOT_TAKEN = "ba bo km lo my sa tg tt yi".split()  # Settings offers them (Whisper knows them); Deepgram's page doesn't


@pytest.fixture
def server(net):
    """The server refuses the languages in `server`, as today's worker says it (503), and hears the rest."""
    import httpx

    refuses, real = set(), httpx.post

    def post(url, **kw):
        real(url, **kw)
        return Resp(503) if dict(kw["params"])["language"] in refuses else OK

    httpx.post = post
    yield refuses
    httpx.post = real


def test_a_refused_language_leaves_the_server_in_use_for_the_rest(net, server, whisper, user):
    server.add("ta")
    user("ta")
    assert session.heard(CLIP)[0] == "whisper words"
    user("en")
    assert session.heard(CLIP)[0] == "heard by the server"
    assert sent(net) == ["ta", "en-IN"]


def test_a_refused_language_isnt_asked_again_for_a_while(net, server, whisper, user, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(cloud_stt.time, "monotonic", lambda: now[0])
    server.add("ta")
    user("ta")
    for _ in range(3):
        assert session.heard(CLIP)[0] == "whisper words"
    assert sent(net) == ["ta"]
    now[0] += cloud_stt._COOLDOWN_S + 1  # it was only busy: the language comes back
    server.clear()
    assert session.heard(CLIP)[0] == "heard by the server"


def test_a_server_that_doesnt_answer_is_still_put_aside_for_every_language(net, whisper, user):
    net[1]["resp"] = OSError("offline")
    user("ta")
    session.heard(CLIP)
    net[1]["resp"] = OK
    user("en")
    assert session.heard(CLIP)[0] == "whisper words" and len(net[0]) == 1


@pytest.mark.parametrize("lang", NOT_TAKEN + ["xx", "la", "yue"])
def test_a_language_the_server_doesnt_take_goes_straight_to_whisper(net, server, whisper, user, lang):
    user(lang)
    assert session.heard(CLIP)[0] == "whisper words" and not net[0]
    assert whisper[0]["language"] == hearing.whisper_language(lang)
    user("en")
    assert session.heard(CLIP)[0] == "heard by the server"


def test_the_nine_are_still_offered():
    assert set(NOT_TAKEN) <= {i["value"] for i in hearing.choices("en")}


def test_every_other_choice_still_goes_to_the_server(net, server, whisper, user):
    asked = [i["value"] for i in hearing.choices("en") if i["value"] not in NOT_TAKEN]
    for c in asked:
        user(c)
        assert session.heard(CLIP)[0] == "heard by the server", c
    assert not whisper and len(net[0]) == len(asked) > 40


@pytest.mark.parametrize("lang", ["en", "en-IN", "pt-BR", "multi", None])
def test_an_accent_goes_by_its_language(net, server, lang):
    assert cloud_stt.transcribe(CLIP, language=lang).text == "heard by the server"
