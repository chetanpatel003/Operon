"""Background job tools: what runs freely and what needs the user's yes."""

from pathlib import Path

import pytest

from backend.agents import tools


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    (tmp_path / "output").mkdir()
    return tmp_path


def test_ordinary_work_needs_no_approval(ws):
    for cmd in [
        "python tmp/build.py",
        "Get-ChildItem output",
        "Set-Content -Path output/notes.md -Value 'hi'",
        "Remove-Item tmp/scratch.txt",
        "python -m pip install --target tmp/pylib reportlab",
    ]:
        assert tools.needs_approval(cmd, ws) is None, cmd


def test_changes_outside_the_folder_need_approval(ws):
    assert tools.needs_approval(r"Remove-Item C:\Users\me\Documents\report.docx", ws)
    assert tools.needs_approval(r"Move-Item $env:USERPROFILE\Desktop\a.txt b.txt", ws)
    assert tools.needs_approval("Stop-Computer", ws)
    assert tools.needs_approval("format-volume -DriveLetter D", ws)
    # Inside the job's own folder (absolute path) is fine.
    assert tools.needs_approval(f"Remove-Item {ws}\\tmp\\x.txt", ws) is None


def test_writes_stay_inside_the_folder(ws):
    assert "wrote output" in tools.write_file(ws, "output/a.md", "# hi").replace("\\", "/")
    assert (ws / "output" / "a.md").read_text(encoding="utf-8") == "# hi"
    with pytest.raises(PermissionError):
        tools.write_file(ws, "../escape.txt", "nope")
    with pytest.raises(PermissionError):
        tools.write_file(ws, str(Path.home() / "oculiz-escape.txt"), "nope")


def test_reading_and_listing(ws):
    tools.write_file(ws, "output/a.md", "line1\nline2\nline3")
    assert tools.read_file(ws, "output/a.md", offset=1, limit=1).startswith("line2")
    assert "a.md" in tools.list_dir(ws, "output")


def test_html_to_text_drops_scripts_and_keeps_words():
    html = "<html><head><style>x{}</style></head><body><script>alert(1)</script><h1>Title</h1><p>Hello &amp; welcome</p></body></html>"
    text = tools.html_to_text(html)
    assert "alert" not in text and "Title" in text and "Hello & welcome" in text
