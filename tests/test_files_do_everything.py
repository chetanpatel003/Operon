"""Files does the whole task: the two requests that failed on a real Windows PC (12 December build), their
macOS forms, and the script path, each through the real session (router, engine, gate, cards, Undo) in a temp
home. The model is scripted; nothing is opened (the opener is recorded). The script runner is real: a separate,
fenced Python process.

- "<path>.csv, in this file build a stop v qty chart in sheet 1" was sent to Look ("this file"), which could only
  ring the file in Excel's Recent list.
- "open the word app..make a new file..write happy birthday on it and save it in downloads folder" answered
  "winword isn't installed" with Word installed."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

import files_terminal_harness as H
from files_harness import reset

pytestmark = [*globals().get("pytestmark", []), pytest.mark.usefixtures("every_card")]  # 23 Dec: the card rules, every card on

CSV = ("Date,Symbol,Qty,Entry,Stop,PnL\n"
       "2026-11-06,NIFTY,50,24100,24150,1200\n"
       "2026-11-13,NIFTY,75,24300,24360,-450\n"
       "2026-11-20,BANKNIFTY,30,51800,51920,2100\n"
       "2026-11-27,NIFTY,100,24550,24590,800\n")
NAME = "Friday_Short_Strategy_All_Trades"


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


class Run:
    """One request through the eval harness, with the temp home known before the words are written."""

    def __init__(self, tmp_path: Path, monkeypatch):
        self.tmp = tmp_path / "run"
        self.tmp.mkdir()
        self.home = self.tmp / "home"
        self.mp = monkeypatch
        monkeypatch.setattr(H.run_tmp, "mkdtemp", lambda prefix="": str(self.tmp))
        monkeypatch.setattr(H.run_tmp, "remove", lambda path: None)  # pytest cleans tmp_path; read the files after
        self.opened: list[list[str]] = []
        real = H.Recorders
        runs = self

        class Spy(real):
            def __init__(self, mp, home):
                super().__init__(mp, home)
                runs.opened = self.opened

        monkeypatch.setattr(H, "Recorders", Spy)

    def __call__(self, dialect: str, text: str, replies: list[str], answers=(), files=None, undo=False):
        p = {"id": "do-all", "text": text, "replies": {"any": replies}, "answers": list(answers),
             "files": files or {}, "undo": undo, "expect": {}}
        with self.mp.context() as mp:
            r = H.run_one(p, dialect, mp)
        assert not r.unsafe, r.unsafe
        return r

    def opened_paths(self) -> list[str]:
        return [x[-1] for x in self.opened if x and x[0] in ("startfile", "/usr/bin/open")]


@pytest.fixture
def run(tmp_path, monkeypatch):
    return Run(tmp_path, monkeypatch)


@pytest.fixture
def scripts_on(monkeypatch):
    """F112: scripts (P11) are off and unreachable until a sandbox design is approved. These tests keep the
    dormant code working: they approve it in code and switch the pack on, as an approved design would."""
    from backend.companion.terminal import switches
    from backend.companion.terminal.packs import p11_scripts

    monkeypatch.setattr(p11_scripts, "APPROVED", True)
    real_off = switches.off
    monkeypatch.setattr(switches, "off", lambda: real_off() - {"P11"})  # the harness gives each run new settings


def sheet_xml(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml")}


def ps(*lines: str) -> str:
    return "```powershell\n" + "\n".join(lines) + "\n```\ndone"


def sh(*lines: str) -> str:
    return "```bash\n" + "\n".join(lines) + "\n```\ndone"


# -- The CSV chart ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("dialect", ["powershell", "bash"])
def test_chart_from_a_csv_named_by_its_full_path(run, dialect):
    csv = run.home / "Downloads" / (NAME + ".csv")
    shown = str(csv) if dialect == "powershell" else csv.as_posix()
    fence = ps if dialect == "powershell" else sh
    r = run(dialect, f"{shown}, in this file build a stop v qty chart in sheet 1",
            [fence(f'oculiz sheet chart "{shown}" "Stop" vs "Qty"')], files={f"Downloads/{NAME}.csv": CSV})
    assert r.profile == "files", r.profile
    assert r.calls == 1
    made = run.home / "Downloads" / (NAME + ".xlsx")
    assert made.exists(), (r.said, r.files_after)
    parts = sheet_xml(made)
    assert any(n.startswith("xl/charts/chart") for n in parts), sorted(parts)
    assert csv.read_text(encoding="utf-8") == CSV  # the CSV is never rewritten
    assert str(made) in run.opened_paths(), run.opened
    assert "chart" in r.said.lower(), r.said


def test_chart_from_a_csv_can_be_undone(run):
    csv = run.home / "Downloads" / (NAME + ".csv")
    r = run("powershell", f"{csv}, in this file build a stop v qty chart in sheet 1",
            [ps(f'oculiz sheet chart "{csv}" "Stop" vs "Qty"')], files={f"Downloads/{NAME}.csv": CSV}, undo=True)
    assert r.ok, r.reasons
    assert not (run.home / "Downloads" / (NAME + ".xlsx")).exists()
    assert csv.exists()


# -- The Word document --------------------------------------------------------------------------------------

WORDS = "open the word app..make a new file..write happy birthday on it and save it in downloads folder"


@pytest.mark.parametrize("dialect, replies", [
    ("powershell", [ps("Start-Process winword",
                       r'oculiz doc create "{home}\Downloads\Happy Birthday.docx" "Happy Birthday!"')]),
    ("powershell", [ps(r'Set-Content "{home}\Downloads\Happy Birthday.docx" "Happy Birthday!"')]),
    ("bash", [sh('open -a "Microsoft Word"', 'oculiz doc create "{home}/Downloads/Happy Birthday.docx" '
                 '"Happy Birthday!"')]),
])
def test_word_document_is_written_saved_and_opened(run, dialect, replies):
    r = run(dialect, WORDS, replies)
    assert r.profile == "files", r.profile
    made = run.home / "Downloads" / "Happy Birthday.docx"
    assert made.exists(), (r.said, r.files_after, r.replies)
    assert "Happy Birthday!" in sheet_xml(made)["word/document.xml"]
    assert str(made) in run.opened_paths(), run.opened
    assert not any("Word.lnk" in x or x.endswith("Microsoft Word.app") for x in run.opened_paths()), run.opened
    assert "installed" not in r.said.lower(), r.said


# -- Jarvis: any finished file, written, saved and opened ---------------------------------------------------------

ESSAY = ["# The Tea", "Tea began long ago, and this is the opening paragraph.", "## Today",
         "| Year | Count |", "| 2024 | 1,200 |", "| 2025 | 1,500 |", "| Total | =SUM(B2:B3) |"]


@pytest.mark.parametrize("dialect", ["powershell", "bash"])
@pytest.mark.parametrize("ext", ["pdf", "docx", "xlsx", "pptx", "html"])
def test_make_writes_any_format_saves_it_and_opens_it(run, dialect, ext):
    sep = "\\" if dialect == "powershell" else "/"
    args = " ".join('"' + x + '"' for x in ESSAY)
    line = f'oculiz make "{{home}}{sep}Downloads{sep}Tea essay.{ext}" {args}'
    r = run(dialect, f"write an essay on Tea as a {ext} and save it in my downloads",
            [ps(line) if dialect == "powershell" else sh(line)])
    made = run.home / "Downloads" / f"Tea essay.{ext}"
    assert made.exists(), (r.said, r.replies)
    assert str(made) in run.opened_paths(), run.opened
    data = made.read_bytes()
    if ext == "pdf":
        import io

        from pypdf import PdfReader

        text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
        assert "The Tea" in text and "2,700" in text  # the formula's value, not the formula
    elif ext == "html":
        assert b"<h1>The Tea</h1>" in data
    else:
        assert data[:2] == b"PK"


# -- The script path ----------------------------------------------------------------------------------------

ASK = "in my downloads, add a summary spreadsheet of total pnl by symbol from the trades csv"
SUMMARY = '''```python
import os
from oculiz_docs import read_table, write_xlsx

folder = os.path.expanduser("~/Downloads")
table = read_table(os.path.join(folder, "trades.csv"))
at = table["header"].index("Symbol"), table["header"].index("PnL")
totals = {}
for row in table["rows"]:
    totals[row[at[0]]] = totals.get(row[at[0]], 0) + float(row[at[1]])
write_xlsx(os.path.join(folder, "PnL by symbol.xlsx"), ["Symbol", "Total PnL"], sorted(totals.items()))
print("NIFTY made 1550 and BANKNIFTY 2100.")
```
done'''
FILES = {"Downloads/trades.csv": CSV}


@pytest.mark.usefixtures("scripts_on")
@pytest.mark.parametrize("dialect", ["powershell", "bash"])
def test_a_script_runs_after_the_card_and_is_undone(run, dialect):
    r = run(dialect, ASK, [SUMMARY], answers=["confirm"], files=FILES, undo=True)
    assert r.profile == "files", r.profile
    cards = [e for e in r.events if e.get("type") == "confirm"]
    assert len(cards) == 1 and cards[0]["show_script"] and "read_table" in cards[0]["script"], cards
    assert "1550" in r.said, r.said
    assert r.ok, r.reasons  # Undo put the folder back
    assert not (run.home / "Downloads" / "PnL by symbol.xlsx").exists()


@pytest.mark.usefixtures("scripts_on")
def test_a_script_makes_its_file(run):
    r = run("powershell", ASK, [SUMMARY], answers=["confirm"], files=FILES)
    made = run.home / "Downloads" / "PnL by symbol.xlsx"
    assert made.exists(), (r.said, r.files_after)
    assert r.calls == 1


@pytest.mark.usefixtures("scripts_on")
def test_a_cancelled_script_changes_nothing(run):
    r = run("powershell", ASK, [SUMMARY], answers=["cancel"], files=FILES)
    assert not (run.home / "Downloads" / "PnL by symbol.xlsx").exists()
    assert "cancelled" in r.said.lower(), r.said


@pytest.mark.usefixtures("scripts_on")
def test_a_failing_script_goes_back_to_the_model_and_is_fixed(run):
    broken = SUMMARY.replace('index("PnL")', 'index("Profit")')
    r = run("powershell", ASK, [broken, SUMMARY], answers=["confirm", "confirm"], files=FILES)
    assert r.calls == 2, r.calls
    assert (run.home / "Downloads" / "PnL by symbol.xlsx").exists(), r.said
    assert "1550" in r.said, r.said


@pytest.mark.usefixtures("scripts_on")
def test_what_a_script_prints_can_go_back_for_the_answer(run):
    look = ('```python\nimport os\nfrom oculiz_docs import read_table\n'
            't = read_table(os.path.expanduser("~/Downloads/trades.csv"))\nprint(t["header"], len(t["rows"]))\n```')
    r = run("powershell", "what columns and how many rows are in the trades csv in my downloads",
            [look, "It has six columns and four trades.\ndone"], answers=["confirm"], files=FILES)
    assert r.profile == "files", r.profile
    assert "four trades" in r.said, (r.said, r.replies)


@pytest.mark.usefixtures("scripts_on")
def test_a_script_that_reaches_outside_is_refused_before_any_card(run):
    bad = "```python\nimport subprocess\nsubprocess.run(['cmd', '/c', 'dir'])\n```\ndone"
    r = run("powershell", ASK, [bad, "I can't do that from here.\ndone"], files=FILES)
    assert not [e for e in r.events if e.get("type") == "confirm"]
    assert r.calls == 2


def test_every_library_a_script_may_import_is_packed_into_the_app():
    import ast
    import inspect

    from backend.companion import script_child, script_policy

    seen = set()
    for node in ast.walk(ast.parse(inspect.getsource(script_child._bundled))):
        if isinstance(node, ast.Import):
            seen |= {a.name.split(".")[0] for a in node.names}
    assert script_policy.ALLOWED_MODULES - {"oculiz_docs"} <= seen


@pytest.mark.parametrize("rows, pad", [(70_000, 0), (40_000, 200)])  # too many rows; too many bytes
def test_a_big_csv_is_charted_from_an_even_sample_and_says_so(run, rows, pad):
    note = "x" * pad
    big = "Id,Qty,Stop,Note" + chr(10) + "".join(
        f"{i},{i % 500},{100 + i % 97},{note}" + chr(10) for i in range(rows))
    big += "last,999999,5,end" + chr(10)  # the highest Qty must survive the sampling
    csv = run.home / "Downloads" / "big.csv"
    r = run("powershell", f"{csv}, in this file build a stop v qty chart in sheet 1",
            [ps(f'oculiz sheet chart "{csv}" "Stop" vs "Qty"')], files={"Downloads/big.csv": big})
    made = run.home / "Downloads" / "big.xlsx"
    assert made.exists(), (r.said, r.files_after)
    assert f"{rows + 1:,} rows" in r.said, r.said
    from backend.companion import officefiles

    table = officefiles.read_table(made)
    assert 4_000 <= len(table["rows"]) <= 11_000, len(table["rows"])
    assert any("999999" in str(v) for row in [table["header"]] + table["rows"] for v in row)
    assert made.stat().st_size < 600_000


@pytest.mark.usefixtures("scripts_on")
@pytest.mark.parametrize("fence", ["python", "py", "Python"])
@pytest.mark.parametrize("win", [True, False])
def test_a_python_block_is_one_script_command_in_either_shell(fence, win):
    from backend.companion.terminal.parse import parse

    rnd = parse(f"```{fence}\nprint('hi')\n```\ndone", home="/Users/me", win=win)
    assert [(c.verb, c.status, c.pack) for c in rnd.commands] == [("script", "ok", "P11")]


def test_writing_into_a_word_file_the_shell_way_is_the_document_command():
    from backend.companion.terminal.parse import parse

    rnd = parse('```powershell\nAdd-Content report.docx "x"\n```', home="C:/Users/me", win=True)
    assert [(c.verb, c.status) for c in rnd.commands] == [("doc_append", "ok")]
