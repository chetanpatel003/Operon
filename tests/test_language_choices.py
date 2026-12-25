"""Settings' language list comes from the backend, and a saved language is never replaced by one the user didn't pick
(24 Dec: the page offered English and Detect only, showed a saved "hi" as English, and any change on that page then
saved "en" over it)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import settings
from backend.companion import hearing
from backend.voice import cloud_stt

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "frontend" / "extras.js").read_text(encoding="utf-8")
HTML = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
TABLE = {code for codes in hearing._SCRIPTS.values() for code in codes.split()}


@pytest.fixture
def client():
    from backend.main import app

    return TestClient(app)


def served(client):
    return client.get("/api/companion/languages").json()


# -- the backend's list ----------------------------------------------------------------------------------------------
def test_the_choices_are_auto_english_and_what_both_recognisers_hear(client):
    from faster_whisper.tokenizer import _LANGUAGE_CODES

    d = served(client)
    values = [i["value"] for i in d["items"]]
    assert values[:3] == ["auto", "en", "hi"] and len(values) == len(set(values)) and d["selected"] == "en"
    # bug 46: the Latin-script ones too, when Deepgram's nova-3 is known to take them
    assert set(values) - {"auto", "en"} == {c for c in _LANGUAGE_CODES if len(c) == 2 and c != "en"
                                            and c in TABLE | cloud_stt.LANGUAGES}
    assert {"fr", "es", "de", "pt", "it", "tr", "vi", "ta"} <= set(values)


def test_a_language_only_one_recogniser_hears_is_not_added(client, monkeypatch):
    values = {i["value"] for i in served(client)["items"]}
    assert not values & {"la", "mt", "lb", "jw"}  # Whisper only
    assert not values & {"zu", "xh", "rw"}  # Deepgram only
    monkeypatch.setattr(cloud_stt, "LANGUAGES", frozenset({"mt"}))
    values = {i["value"] for i in served(client)["items"]}
    assert "mt" in values and "fr" not in values and "ta" in values


def test_every_choice_can_be_heard_by_both_recognisers(client):
    """Whisper raises on a code it doesn't know; the server turns a code its pattern refuses into "multi"."""
    from faster_whisper.tokenizer import _LANGUAGE_CODES

    worker = (ROOT / "worker" / "src" / "index.js").read_text(encoding="utf-8")
    accepts = re.compile(re.search(r"const LISTEN_LANGS = /(.+?)/;", worker).group(1))
    for i in served(client)["items"]:
        assert hearing.language(i["value"]) in (None, *_LANGUAGE_CODES)
        assert accepts.match(hearing.listen_as("en_IN", i["value"]))


def test_the_hints_say_what_listening_does(client):
    items = {i["value"]: i for i in served(client)["items"]}
    assert items["hi"]["label"] == "Hindi / Hinglish" and items["auto"]["label"] == "Auto"
    for value, i in items.items():
        mixed = hearing.listen_as("en_IN", value) == "multi"
        assert i["hint"] and ("only" in i["hint"]) is not mixed


def test_without_whisper_the_basic_choices_are_still_there(monkeypatch):
    monkeypatch.setattr(hearing, "_whisper_codes", lambda: frozenset())
    assert [i["value"] for i in hearing.choices("en")] == ["auto", "en", "hi"]


@pytest.mark.parametrize("value", ["hi", "ta", "auto", "en", "fr"])
def test_a_choice_round_trips(client, value):
    assert client.post("/api/companion/settings", json={"companion_language": value}).json()["companion_language"] == value
    assert settings.load()["companion_language"] == value and served(client)["selected"] == value


def test_an_unknown_saved_value_is_offered_as_itself_and_kept(client):
    settings.save_raw({"companion_language": "xx-Odd"})
    d = served(client)
    assert d["selected"] == "xx-Odd"
    assert [i["label"] for i in d["items"] if i["value"] == "xx-Odd"] == ["xx-Odd"]
    client.post("/api/companion/settings", json={"companion_voice_replies": True})
    assert settings.load()["companion_language"] == "xx-Odd"


# -- the page --------------------------------------------------------------------------------------------------------
def test_the_page_has_no_language_list_of_its_own():
    assert re.search(r'<select id="cmpLanguage">(.*?)</select>', HTML).group(1) == ""
    assert 'id="cmpLanguageNote"' in HTML
    assert not re.search(r'cmp\.lang\.value\s*=[^=;]*["\']', JS)  # no language written into the page's code
    assert not re.search(r'<option value="(?:%s)"' % "|".join(sorted(TABLE | {"en"})), JS)


HARNESS = """
const unesc = (s) => s.replace(/&lt;/g, "<").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
const select = () => { let opts = [], v = "";
  return { dataset: {}, get value() { return v; }, set value(x) { v = opts.some((o) => o[0] === x) ? x : ""; },
    set innerHTML(h) { opts = [...h.matchAll(/<option value="(.*?)">(.*?)<\\/option>/g)].map((m) => [unesc(m[1]), unesc(m[2])]); v = opts.length ? opts[0][0] : ""; },
    get options() { return opts; } }; };
const box = () => ({ checked: true, value: "x", dataset: {} });
const cmp = new Proxy({ lang: select(), langNote: { textContent: "" } }, { get: (t, k) => (t[k] ||= box()) });
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
const segValue = () => "hover", nudgeOverlays = () => {}, loadCompanion = async () => {};
global.setTimeout = () => 0;
const [data, pick] = JSON.parse(process.argv[2]);
let posted = null;
global.fetch = async (url, o) => { if (o) { posted = JSON.parse(o.body); return {}; }
  if (!data) throw new Error("restarting"); return { json: async () => data }; };
%s
(async () => {
  await loadLanguages();
  const shown = cmp.lang.value, note = cmp.langNote.textContent;
  if (pick) cmp.lang.value = pick;
  await saveCompanion();
  console.log(JSON.stringify({ shown, note, options: cmp.lang.options, posted }));
})();
"""


def page(tmp_path, data, pick=None) -> dict:
    """What the page shows for what the backend served, and what it posts when any setting on it is saved."""
    part = lambda a, b: JS[JS.index(a):JS.index(b, JS.index(a))]
    f = tmp_path / "lang.js"
    f.write_text(HARNESS % (part("  async function loadLanguages()", "\n  }\n") + "\n  }\n"
                            + part("  async function saveCompanion(", "  [cmp.enabled,")), encoding="utf-8")
    r = subprocess.run(["node", str(f), json.dumps([data, pick])], capture_output=True, text=True, encoding="utf-8",
                       timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


node = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")


@node
@pytest.mark.parametrize("saved", ["hi", "ta", "auto", "en", "xx-Odd", 'a"<b'])
def test_the_page_shows_the_saved_value_and_saves_it_back_unchanged(client, tmp_path, saved):
    settings.save_raw({"companion_language": saved})
    out = page(tmp_path, served(client))
    assert out["shown"] == saved and out["posted"]["companion_language"] == saved
    client.post("/api/companion/settings", json=out["posted"])
    assert settings.load()["companion_language"] == saved


@node
def test_the_page_names_the_languages_and_saves_the_one_picked(client, tmp_path):
    out = page(tmp_path, served(client), pick="ta")
    names = dict(out["options"])
    assert (names["en"], names["hi"], names["ta"]) == ("English", "Hindi / Hinglish", "Tamil")
    assert (names["fr"], names["es"], names["de"]) == ("French", "Spanish", "German")
    assert not [c for c, n in names.items() if n == c]  # the page has a name for each
    assert out["note"] == "Listens as English only" and out["posted"]["companion_language"] == "ta"
    rest = [n for _, n in out["options"][3:]]
    assert rest == sorted(rest)


@node
def test_a_page_that_could_not_load_the_list_saves_no_language(tmp_path):
    assert "companion_language" not in page(tmp_path, None)["posted"]
