"""Jarvis: Oculiz does what it's told, completely, whatever the work.

- Any finished file from one content format (backend/companion/deliverables.py): Word, PDF, Excel, PowerPoint, CSV,
  Markdown, text and web pages, with headings, lists, tables, formulas and charts. Files makes them with
  `oculiz make` (tests/test_files_do_everything.py runs that end to end); background jobs with make_file.
- The engine hands longer work to a background job (`job "<task>"`), in every mode, as it hands files to Files.
- A background job runs on Oculiz AI when no own key can run tools, saves where the user said (never overwriting)
  and opens what it made; the job gate passes the user's usual folders and asks for anything else.
- "use Claude", "switch to Gemini", "go back to auto" switch the AI that answers (one saved choice).
- Own keys are on in this build; Settings → Engine is plain switches.
Fakes only; no model, network, window or real folder is touched (tmp_path stands in for home)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from backend.companion import deliverables as D
from backend.companion.engine import entry
from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import SYSTEM, ScriptedPlanner
from tests.engine_fakes import DirectActor, RecHost, mail_driver

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

REPORT = ["# Quarkle Sales", "A first paragraph with **bold** words.", "## Summary", "- Online up 31%", "- Stores flat",
          "1. Keep going", "2. Review hours", "> Mention the hires.", "## Numbers", "| Month | Sales | Growth |",
          "|---|---|---|", "| July | $12,000 | 5% |", "| August | 13,500 | 12.5% |", "| Total | =SUM(B2:B3) | |",
          "chart: column Sales vs Month", "---", "## Next", "Plan the next quarter."]


# -- the content format ---------------------------------------------------------------------------------------------------

def test_parse_reads_every_kind_of_block():
    kinds = [b["kind"] for b in D.parse(REPORT)]
    assert kinds == ["title", "para", "heading", "bullet", "bullet", "number", "number", "quote", "heading", "table",
                     "chart", "break", "heading", "para"]
    table = next(b for b in D.parse(REPORT) if b["kind"] == "table")
    assert table["header"] == ["Month", "Sales", "Growth"] and len(table["rows"]) == 3  # the |---| row is skipped
    chart = next(b for b in D.parse(REPORT) if b["kind"] == "chart")
    assert chart == {"kind": "chart", "type": "column", "y": "Sales", "x": "Month"}


def test_a_model_can_put_line_breaks_inside_one_argument():
    assert D.lines_of(["# T\\nA paragraph", "B"]) == ["# T", "A paragraph", "B"]


@pytest.mark.parametrize("cell,want", [("1,200", 1200.0), ("$1,200.50", 1200.5), ("12%", 0.12), ("(300)", -300.0),
                                       ("-4", -4.0), ("€9", 9.0), ("July", None), ("1.2.3", None), ("", None)])
def test_number(cell, want):
    assert D.number(cell) == want


def test_formulas_are_worked_out_for_formats_that_cannot_calculate():
    rows = D.computed(["Item", "Qty", "Price", "Total"],
                      [["A", "2", "$3.50", "=B2*C2"], ["B", "4", "1,000", "=B3*C3"], ["Sum", "=SUM(B2:B3)", "", "=SUM(D2:D3)"],
                       ["Avg", "=AVERAGE(B2:B3)", "", "=D4/2"]])
    assert [r[3] for r in rows] == ["7", "4,000", "4,007", "2,003.50"] and rows[3][1] == "3"


@pytest.mark.parametrize("bad", ["=__import__('os').system('x')", "=VLOOKUP(A1,B:C,2)", "=A1+", "=" + "1+" * 300 + "1"])
def test_a_formula_it_cannot_work_out_stays_as_written_and_runs_nothing(bad):
    assert D.computed(["A"], [[bad]])[0][0] == bad


# -- every format -----------------------------------------------------------------------------------------------------------

def test_word():
    data = D.render("r.docx", REPORT)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        doc = z.read("word/document.xml").decode("utf-8")
        assert set(z.namelist()) >= {"[Content_Types].xml", "word/document.xml", "word/styles.xml"}
    assert "Quarkle Sales" in doc and "<w:tbl>" in doc and "<w:b/>" in doc and 'w:type="page"' in doc
    assert "25,500" in doc and "=SUM" not in doc  # the total, not the formula


def test_pdf():
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(D.render("r.pdf", REPORT)))
    text = "\n".join(p.extract_text() for p in pdf.pages)
    assert len(pdf.pages) == 2  # the --- is a page break
    assert "Quarkle Sales" in text and "Mention the hires." in text and "25,500" in text and "**" not in text


def test_excel_keeps_formulas_numbers_and_the_chart():
    with zipfile.ZipFile(io.BytesIO(D.render("r.xlsx", REPORT))) as z:
        names = z.namelist()
        sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        book = z.read("xl/workbook.xml").decode("utf-8")
    assert any(n.startswith("xl/charts/chart") for n in names)
    assert "<f>SUM(B2:B3)</f>" in sheet and "<v>12000</v>" in sheet
    assert 'name="Numbers"' in book and 'name="Notes"' in book  # the table's heading names its sheet; the words go to Notes


def test_powerpoint_has_a_title_slide_a_slide_per_heading_a_chart_and_notes():
    from pptx import Presentation

    prs = Presentation(io.BytesIO(D.render("r.pptx", REPORT)))
    titles = [s.shapes.title.text for s in prs.slides]
    assert titles == ["Quarkle Sales", "Summary", "Numbers", "Next"]
    numbers = prs.slides[2]
    assert any(sh.has_chart for sh in numbers.shapes)
    assert "Mention the hires." in prs.slides[1].notes_slide.notes_text_frame.text


def test_csv_text_markdown_and_web_page():
    csv = D.render("r.csv", REPORT).decode("utf-8-sig")
    assert csv.splitlines()[0] == "Month,Sales,Growth" and "25,500" in csv
    txt = D.render("r.txt", REPORT).decode("utf-8")
    assert txt.startswith("Quarkle Sales\n=============") and "  • Online up 31%" in txt
    assert D.render("r.md", REPORT).decode("utf-8").startswith("# Quarkle Sales\n")
    page = D.render("r.html", REPORT + ["<script>alert(1)</script>"]).decode("utf-8")
    assert "<h1>Quarkle Sales</h1>" in page and "<b>bold</b>" in page and "<script>" not in page


def test_unknown_formats_and_empty_content_are_refused_in_words():
    with pytest.raises(D.MakeError, match="docx"):
        D.render("r.exe", ["x"])
    with pytest.raises(D.MakeError, match="nothing"):
        D.render("r.pdf", ["", "  "])


# -- the engine hands work to a background job ----------------------------------------------------------------------------

class Jobs:
    def __init__(self, error=""):
        self.asked, self.error = [], error

    async def start(self, what):
        self.asked.append(what)
        if self.error:
            raise RuntimeError(self.error)
        return {"id": "j1", "title": "Quarkle cafes"}


@pytest.mark.parametrize("driver", [mail_driver, NoWindow])
async def test_a_job_line_starts_a_background_job_in_a_dry_run_and_touches_nothing(driver):
    d = driver()
    j = Jobs()
    goal = "find the best Quarkle cafes and make a sheet"
    e = Engine(goal=goal, driver=d, planner=ScriptedPlanner(['job "Find the 5 best Quarkle cafes; make a sheet"\n']),
               host=RecHost(), actor=DirectActor(d), jobs=j)
    res = await e.run()
    assert res.mode == Mode.DRY_RUN and res.outcome == DONE and "background" in res.line
    assert j.asked[0].startswith("Find the 5 best Quarkle cafes") and goal in j.asked[0]  # the user's own words go too
    assert e.actor.calls == []
    assert [r["phase"] for r in e.trace.records if r["event"] == "job"] == ["start", "end"]


async def test_a_job_that_cannot_start_says_why():
    res = await Engine(goal="x y z", driver=mail_driver(), planner=ScriptedPlanner(['job "research Quarkle"\n']),
                       host=RecHost(), actor=DirectActor(mail_driver()), jobs=Jobs("Sign in to Oculiz")).run()
    assert res.outcome == FAILED and "Sign in to Oculiz" in res.line


async def test_without_jobs_the_line_is_a_bad_line():
    e = Engine(goal="x", driver=mail_driver(), planner=ScriptedPlanner(['job "research it"\n', 'done "ok"\n']),
               host=RecHost(), actor=DirectActor(mail_driver()))
    await e.run()
    assert e._bad == 1


def test_the_planner_knows_every_way_to_finish_a_task():
    assert 'job "the whole task"' in SYSTEM and 'files "the task"' in SYSTEM and 'play "what"' in SYSTEM
    assert "Pick the way that finishes the job" in SYSTEM and "Word, PDF, Excel, PowerPoint" in SYSTEM


async def test_jobs_host_starts_a_companion_job_and_shows_the_handoff(monkeypatch):
    from types import SimpleNamespace

    from backend.agents import jobs

    seen = {}

    async def start(task, title="", source="app"):
        seen.update(task=task, title=title, source=source)
        return {"id": "j9", "title": title}

    monkeypatch.setattr(jobs, "start", start)
    events = []
    out = await entry.JobsHost(SimpleNamespace(emit=events.append), None).start("Research Quarkle\nmore")
    assert seen == {"task": "Research Quarkle\nmore", "title": "Research Quarkle", "source": "companion"}
    assert out["id"] == "j9" and events == [{"type": "handoff", "job": "j9", "title": "Research Quarkle"}]


# -- background jobs: any AI, any file, saved where asked, opened -----------------------------------------------------------

async def test_a_job_runs_on_oculiz_ai_when_no_own_key_runs_tools(monkeypatch):
    from backend import config, edition, oculiz_account
    from backend.agents import jobs

    async def guest():
        return True

    monkeypatch.delenv("OCULIZ_FAKE_BRAIN", raising=False)
    monkeypatch.setattr(edition, "OWN_AI_KEYS", True)
    monkeypatch.setattr(config, "get_key", lambda provider: None)
    monkeypatch.setattr(oculiz_account, "ensure_guest", guest)
    assert await jobs.pick_model() == ("oculiz_ai", "oculiz-ai")


def test_job_errors_on_oculiz_ai_use_its_own_words():
    from backend.agents import jobs

    assert jobs._friendly("402 out of credit", "oculiz_ai") != "Your AI account ran out of credit. Add credit, then ask it to carry on."


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    for name in ("Downloads", "Documents", "Desktop"):
        (h / name).mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: h))
    return h


def test_make_file_saves_a_copy_where_asked_never_overwrites_and_opens_it(tmp_path, home):
    from backend.agents import tools

    ws = tmp_path / "job"
    ws.mkdir()
    (home / "Downloads" / "Essay.pdf").write_bytes(b"theirs")
    opened = []
    out = tools.make_file(ws, "Essay.pdf", ["# Quarkle", "A paragraph."], "Downloads", True, opener=opened.append)
    assert (ws / "output" / "Essay.pdf").read_bytes()[:5] == b"%PDF-"
    assert (home / "Downloads" / "Essay.pdf").read_bytes() == b"theirs"  # never overwritten
    copy = home / "Downloads" / "Essay (2).pdf"
    assert copy.exists() and opened == [copy] and "opened" in out["message"]
    assert out["made"] == [str(ws.resolve() / "output" / "Essay.pdf"), str(copy)]


@pytest.mark.parametrize("where", ["~/Documents", "my documents", "Documents folder"])
def test_save_folder_knows_the_usual_names(home, where):
    from backend.agents import tools

    assert tools.save_folder(where) == (home / "Documents").resolve()


@pytest.mark.parametrize("where", ["C:/Windows", "/etc", "~/Nope"])
def test_save_folder_refuses_outside_home_or_a_missing_folder(home, where):
    from backend.agents import tools

    with pytest.raises(PermissionError):
        tools.save_folder(where)


def test_make_file_needs_a_name_with_a_type(tmp_path):
    from backend.agents import tools

    with pytest.raises(ValueError):
        tools.make_file(tmp_path, "report", ["x"])


def _decide(name, args, task="write me an essay"):
    from backend.agents import tools
    from backend.companion import gate
    from backend.companion.tasks import Scope

    return gate.decide_job(name, args, tier=tools.TIERS[name], tools=tools.JOB_TOOLS, scope=Scope.from_dict(None),
                           task=task)


def test_the_job_gate_passes_its_own_folder_and_the_usual_folders_and_asks_for_others(home):
    from backend.companion import gate

    assert _decide("make_file", {"name": "a.pdf"}).verdict == gate.PASS
    assert _decide("make_file", {"name": "a.pdf", "save_to": "~/Downloads"}).verdict == gate.PASS
    assert _decide("make_file", {"name": "a.pdf", "save_to": str(home / "Desktop")}).verdict == gate.PASS
    assert _decide("make_file", {"name": "a.pdf", "save_to": "D:/Shared"}).verdict == gate.ASK
    assert _decide("make_file", {"name": "a.pdf", "save_to": "D:/Shared"}, task="save it in D:/Shared").verdict == gate.PASS


def test_the_job_gate_opens_what_the_job_made_and_asks_for_anything_else(tmp_path):
    from backend.companion import gate

    made = str(tmp_path / "Essay.pdf")
    assert _decide("open_file", {"path": made, "_made": [made]}).verdict == gate.PASS
    assert _decide("open_file", {"path": "output/a.pdf", "_folder": str(tmp_path)}).verdict == gate.PASS
    import sys

    outside = "C:/Windows/System32/cmd.exe" if sys.platform == "win32" else "/bin/sh"  # an absolute path on this system
    assert _decide("open_file", {"path": outside, "_folder": str(tmp_path)}).verdict == gate.ASK


def test_the_job_prompt_makes_files_without_python():
    from backend.agents import jobs, tools

    assert "make_file" in jobs.SYSTEM and "pip install" not in jobs.SYSTEM
    assert {"make_file", "open_file"} <= tools.JOB_TOOLS


# -- "use Claude": the AI that answers --------------------------------------------------------------------------------------

@pytest.mark.parametrize("words,name", [("use Claude", "Claude"), ("switch to gemini flash please", "gemini flash"),
                                        ("go back to auto", "auto"), ("Oculiz, use the best model", "the best"),
                                        ("change the model to GPT-4o", "GPT-4o")])
def test_the_words_that_name_an_ai(words, name):
    from backend.companion.engine import model_switch

    assert model_switch.name_of(words) == name


@pytest.mark.parametrize("words", ["use the calculator", "open youtube", "use google to search for Quarkle"])
async def test_words_that_dont_name_an_ai_are_a_task(monkeypatch, words):
    from backend.companion import brain
    from backend.companion.engine import model_switch

    async def connected():
        return ["oculiz_ai"]

    monkeypatch.setattr(brain.registry, "connected_tools", connected)
    assert await model_switch.handle(words) is None


async def test_switching_saves_one_choice_for_every_surface(monkeypatch):
    from backend.companion import brain
    from backend.companion.engine import model_switch

    async def connected():
        return ["oculiz_ai", "claude"]

    monkeypatch.setattr(brain.registry, "connected_tools", connected)
    assert await model_switch.handle("use Claude") == "Now using " + brain.label("claude") + "."
    assert brain.current_choice() == "claude"
    line = await model_switch.handle("switch to gemini")
    # Two kinds of AI only: with no Gemini key of their own there is no Oculiz "Gemini" to switch to; the choice stays.
    assert "isn't connected" in line and brain.current_choice() == "claude"
    assert await model_switch.handle("go back to auto") and brain.current_choice() == "auto"


async def test_an_ai_that_isnt_connected_says_how_to_connect_it(monkeypatch):
    from backend.companion import brain
    from backend.companion.engine import model_switch

    async def connected():
        return ["oculiz_ai"]

    monkeypatch.setattr(brain.registry, "connected_tools", connected)
    line = await model_switch.handle("use Claude")
    assert "isn't connected" in line and brain.current_choice() == "auto"


# -- the build and Settings ------------------------------------------------------------------------------------------------------

def test_own_keys_are_on_in_this_build():
    from backend import edition

    src = (Path(__file__).resolve().parents[1] / "backend" / "edition.py").read_text(encoding="utf-8")
    assert "\nOWN_AI_KEYS = True\n" in src and edition.own_keys()


def test_the_two_switches(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import app
    from tests.conftest import TEST_TOKEN

    monkeypatch.setenv("OCULIZ_SETTINGS_KEY", "k")
    c = TestClient(app, base_url="http://127.0.0.1:7842")
    url = "/api/companion/engine/settings"
    key = {"X-Oculiz-Token": TEST_TOKEN, "X-Oculiz-Settings-Key": "k"}
    assert c.post(url, headers={"X-Oculiz-Token": TEST_TOKEN}, json={"id": "control", "on": True}).status_code == 403
    d = c.post(url, headers=key, json={"id": "control", "on": True}).json()
    assert d["ok"] and d["chosen"] == "drive" and d["consent"]["drive"] is True
    d = c.post(url, headers=key, json={"id": "teach", "on": True}).json()
    assert d["chosen"] == "guide"
    d = c.post(url, headers=key, json={"id": "teach", "on": False}).json()
    assert d["chosen"] == "drive"  # back to doing it, since the mouse-and-keyboard switch is on
    d = c.post(url, headers=key, json={"id": "control", "on": False}).json()
    assert d["chosen"] == "dry_run" and d["effective"] == "dry_run"


def test_the_settings_page_is_switches_with_an_ai_dropdown():
    src = (Path(__file__).resolve().parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")
    assert "Let Oculiz use my mouse and keyboard" in src and 'id: "control"' in src and 'id: "teach"' in src
    assert "/api/companion/models" in src and 'name = "engMode"' not in src  # no mode radios


def test_the_oculiz_pointer_glides_to_what_it_acts_on():
    root = Path(__file__).resolve().parents[1] / "frontend"
    js = (root / "driving-bar.js").read_text(encoding="utf-8")
    css = (root / "companion.css").read_text(encoding="utf-8")
    assert "function pointerTo" in js and "pointerTo(doc, ev, h)" in js and "innerHTML" not in js
    assert ".oculiz-pointer" in css and "pointer-events: none" in css.split(".oculiz-pointer {", 1)[1].split("}", 1)[0]
