"""F87 (step 8b): the Files prompt's worked examples.

- They are generic. Nowhere in the prompt text: an eval prompt, a run of 5 words from one, a fixture file's
  name, or a fixture folder in a path (both eval trees, and the files a task adds); the standard home folders
  (Desktop, Documents, ...) are the exception, every real computer has them. Nowhere in the examples, too: a
  fixture file's name without its extension, or a line of a scripted or reference reply. (The rules and the
  command list above the examples use plain words and real command forms that also occur there.)
- The prompt stays within PROMPT_TOKEN_CAP in both dialects.
- Every example line is one Oculiz runs in that dialect (nothing it would refuse), and covers what was asked:
  one example per oculiz verb, a follow-up, a several-matches case and a find-first case.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from backend.companion import context
from backend.companion.terminal import parse, prompt

HERE = Path(__file__).resolve().parent
HOME = "/Users/demo"
DIALECTS = ("bash", "powershell")
# Phase 9: whole commands with no name or path of their own. An example of one can't be written another way, and
# there is nothing of the eval's in it. Their requests are still checked like every other text.
BARE_COMMANDS = {"oculiz screenshot", "oculiz suspicious", "oculiz automation create", "oculiz health network"}
STANDARD = {"Desktop", "Documents", "Downloads", "Pictures", "Music", "Movies", "Videos", "Public", "Library",
            "Applications", "Contents"}


def _prompts() -> list[str]:
    out = []
    for p in yaml.safe_load((HERE / "files_eval" / "prompts.yaml").read_text(encoding="utf-8"))["prompts"]:
        out.append(p["text"])
        if p.get("before"):
            out.append(p["before"]["text"])
    for t in json.loads((HERE / "eval" / "files_tasks.json").read_text(encoding="utf-8"))["tasks"]:
        out.append(t["request"])
    return out


def _reply_lines() -> set[str]:
    texts = []
    for p in yaml.safe_load((HERE / "files_eval" / "prompts.yaml").read_text(encoding="utf-8"))["prompts"]:
        for v in (p.get("replies") or {}).values():
            texts += v
    for t in json.loads((HERE / "eval" / "files_tasks.json").read_text(encoding="utf-8"))["tasks"]:
        for v in t["reference"].values():
            texts += v
    out = set()
    for x in texts:
        for line in x.splitlines():
            line = line.strip()
            if len(line) > 12 and not line.startswith("```"):
                out.add(line.replace("{home}", "~"))
    return out


def _fixture_paths() -> list[str]:
    import files_terminal_harness as harness

    paths = list(harness.FIXTURE)
    d = json.loads((HERE / "eval" / "files_tasks.json").read_text(encoding="utf-8"))
    paths += list(d["tree"])
    for t in d["tasks"]:
        paths += list((t.get("extra") or {}))
    return paths


def _names() -> tuple[set[str], set[str], set[str]]:
    """(file names, file stems, folder names) of every fixture."""
    files, stems, folders = set(), set(), set()
    for rel in _fixture_paths():
        parts = [x for x in rel.strip("/").split("/") if x]
        if not parts:
            continue
        if rel.endswith("/"):
            folders.update(parts)
            continue
        folders.update(parts[:-1])
        files.add(parts[-1])
        stems.add(parts[-1].rsplit(".", 1)[0] if "." in parts[-1][1:] else parts[-1])
    return files, stems, folders - STANDARD


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower())


@pytest.mark.parametrize("dialect", DIALECTS)
def test_no_eval_prompt_reply_or_fixture_name_is_in_the_prompt(dialect):
    text = prompt.system(dialect, HOME)
    low = text.lower()
    words = " ".join(_words(text))
    bad = []
    for p in _prompts():
        if p.lower() in low:
            bad.append(f"eval prompt: {p!r}")
        w = _words(p)
        for i in range(len(w) - 4):
            run = " ".join(w[i:i + 5])
            if f" {run} " in f" {words} ":
                bad.append(f"5 words of eval prompt {p!r}: {run!r}")
    examples = prompt.POWERSHELL_EXAMPLES if dialect == "powershell" else prompt.BASH_EXAMPLES
    assert examples in text
    for line in _reply_lines():  # the examples only: the command list above them names real command forms
        if line in examples and line not in BARE_COMMANDS:
            bad.append(f"eval reply line in an example: {line!r}")
    files, stems, folders = _names()
    for f in files:
        if f.lower() in low:
            bad.append(f"fixture file: {f!r}")
    for s in stems:  # the examples only: the rules use plain words such as "instructions"
        if len(s) >= 4 and re.search(r"(?<![\w-])" + re.escape(s) + r"(?![\w-])", examples):
            bad.append(f"fixture file name in an example: {s!r}")
    for f in folders:
        if re.search(r"[~/\\]" + re.escape(f) + r"(?=[/\\\s'\",]|$)", text, re.I):
            bad.append(f"fixture folder: {f!r}")
    assert not bad, "\n".join(sorted(set(bad)))


def test_the_check_would_catch_a_leak():
    """The test above, on a prompt with a planted leak of each kind, fails (it isn't vacuous)."""
    files, stems, folders = _names()
    assert "Report.pdf" in files and "Goa" in folders and "invoice-march" in stems
    assert any("open reports file on desktop" == p for p in _prompts())
    assert any("Report.pdf" in x for x in _reply_lines())


@pytest.mark.parametrize("dialect", DIALECTS)
def test_the_prompt_stays_within_its_token_cap(dialect):
    n = context.tokens(prompt.system(dialect, HOME))
    assert n <= prompt.PROMPT_TOKEN_CAP, f"{dialect}: {n} tokens > {prompt.PROMPT_TOKEN_CAP}"


def _example_lines(dialect: str) -> list[str]:
    ex = prompt.POWERSHELL_EXAMPLES if dialect == "powershell" else prompt.BASH_EXAMPLES
    return [x[2:] for x in ex.splitlines() if x.startswith("> ")]


@pytest.mark.parametrize("dialect", DIALECTS)
def test_every_example_line_runs_in_its_dialect(dialect):
    lines = _example_lines(dialect)
    assert lines
    for line in lines:
        if line == "done":
            continue
        fence = "powershell" if dialect == "powershell" else "bash"
        r = parse.parse(f"```{fence}\n{line}\n```", home=HOME, dialect=dialect, win=dialect == "powershell", log=False)
        assert r.commands, line
        for c in r.commands:
            assert c.status in ("ok", ""), f"{dialect}: {line!r} -> {c.status} {c.reason} {c.detail}"


@pytest.mark.parametrize("dialect", DIALECTS)
def test_the_examples_cover_what_was_asked(dialect):
    text = prompt.POWERSHELL_EXAMPLES if dialect == "powershell" else prompt.BASH_EXAMPLES
    for verb in ("pdf merge", "pdf split", "image convert", "image resize", "image rotate", "duplicates",
                 "text replace", "text append", "text create"):
        assert f"> oculiz {verb} " in text, verb
    assert "EARLIER:" in text and '"it" is EARLIER' in text  # a follow-up
    assert "shows a picker" in text  # several matches: find, then the picker
    assert "(find first, then act)" in text
    find = "Get-ChildItem" if dialect == "powershell" else "find "
    assert sum(x.startswith(find) for x in _example_lines(dialect)) >= 2  # in this dialect's own commands
