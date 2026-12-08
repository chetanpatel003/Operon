"""Phase 8, P2: inside files. The only module that reads a file's text for
Files' terminal, edits plain text, makes picture and PDF copies, and hashes
files for duplicates. Python only (Pillow, pypdf, hashlib): no program is
started. Every path goes through files._guard (changes only in approved
folders; reads anywhere but the never-touch list), and every change returns
a journal record for undo: "write" (the old text kept first) or "create" (a
new file or folder Oculiz made; undo deletes it if unchanged since).
Originals of pictures and PDFs are never changed.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from . import files as F
from . import links
from .files import FilesError

TEXT_EDIT_MAX = 2_000_000           # a plain-text file Oculiz edits: at most 2 MB
SEARCH_FILE_MAX = 5_000_000         # a file search_text reads: at most 5 MB
SEARCH_FILES_MAX = 3000             # files search_text looks in
HASH_FILES_MAX = 20000              # files duplicates hashes
NOT_INSIDE = "I can't edit inside that kind of file yet."
OFFICE = {"docx", "doc", "xlsx", "xls", "pptx", "ppt", "pages", "numbers", "key", "pdf", "odt", "ods", "odp", "rtf"}
TEXTISH = {"txt", "md", "markdown", "csv", "tsv", "json", "yaml", "yml", "xml", "html", "htm", "css", "js", "ts",
           "py", "sh", "ps1", "log", "ini", "cfg", "conf", "toml", "tex", "srt", "vtt", ""}
IMAGE_SAVE = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP", "gif": "GIF", "bmp": "BMP", "tiff": "TIFF",
              "tif": "TIFF"}


def _ext(p) -> str:
    n = os.path.basename(str(p)).lower()
    return n.rsplit(".", 1)[-1] if "." in n else ""


def _created(p: Path, made: list | None = None) -> dict:
    return {"op": "create", "to": str(p), "after": F.sig(p), "made": made or []}


# -- reading --------------------------------------------------------------------------------------------------------
def read_text(path: str, task_id: str, head: int | None = None, tail: int | None = None) -> dict:
    """A file's text for the model, capped (files.READ_MAX); only when the user asked about its contents."""
    if _ext(path) in OFFICE - {"pdf", "docx", "xlsx", "pptx"}:
        raise FilesError("not_yet", "I can't read inside that kind of file yet.")
    if _ext(path) == "pdf":
        text = _pdf_text(path, task_id)
    elif _ext(path) in ("docx", "xlsx", "xlsm", "pptx"):
        text = _office_text(path, task_id)
    else:
        text = F.read_text(path, task_id, anywhere=True)
    partial = len(text) >= F.READ_MAX and not head and not tail
    lines = text.splitlines()
    if head:
        lines = lines[:head]
    elif tail:
        lines = lines[-tail:]
    text = "\n".join(lines)[:F.READ_MAX]
    return {"path": str(F._guard(path, task_id, anywhere=True)), "text": text, "chars": len(text),
            "truncated": partial}


def _office_text(path: str, task_id: str) -> str:
    from .. import officefiles

    p = F._guard(path, task_id, anywhere=True)
    try:
        return officefiles.office_text(p, F.READ_MAX)
    except officefiles.OfficeError as e:
        raise FilesError("failed", str(e)) from e
    except (OSError, KeyError, ValueError, SyntaxError) as e:  # a damaged or password-protected file
        raise FilesError("failed", f"I couldn't read {p.name}.") from e


def _pdf_text(path: str, task_id: str) -> str:
    from pypdf import PdfReader

    p = F._guard(path, task_id, anywhere=True)
    try:
        r = PdfReader(str(p))
        out = []
        for page in r.pages[:30]:
            out.append(page.extract_text() or "")
            if sum(len(x) for x in out) > F.READ_MAX:
                break
        return "\n".join(out)[:F.READ_MAX]
    except Exception as e:  # noqa: BLE001: a broken or locked PDF
        raise FilesError("failed", "I couldn't read that PDF.") from e


def search_text(paths: list[str], needle: str, task_id: str, ignore_case: bool = True, recursive: bool = True,
                names_only: bool = True) -> dict:
    """The plain-text files that mention `needle` (names only: no line of text goes back)."""
    if not needle:
        raise FilesError("invalid", "There's nothing to look for.")
    want = needle.lower() if ignore_case else needle
    hits, looked = [], 0
    for root in paths:
        base = F._guard(root, task_id, anywhere=True)
        it = [base] if base.is_file() else (
            (Path(d) / n for d, _ds, ns in links.walk(base) for n in ns) if recursive else base.iterdir())
        for p in it:
            if looked >= SEARCH_FILES_MAX:
                break
            try:
                if not p.is_file() or p.is_symlink() or F.folders.never(p) or p.name.startswith("."):
                    continue
                if _ext(p) not in TEXTISH and _ext(p) != "pdf":
                    continue
                if p.stat().st_size > SEARCH_FILE_MAX:
                    continue
            except OSError:
                continue
            looked += 1
            try:
                text = _pdf_text(str(p), task_id) if _ext(p) == "pdf" else p.read_text("utf-8", errors="replace")
            except (OSError, FilesError):
                continue
            if want in (text.lower() if ignore_case else text):
                hits.append({"name": p.name, "path": str(p), "kind": F.kind_of(p.name), "size": p.stat().st_size,
                             "modified": ""})
    return {"entries": hits[:500], "total": len(hits),
            "needle": needle, "looked": looked, "where": str(paths[0]) if paths else ""}


# -- plain-text edits (backup first: files.write_text) ------------------------------------------------------------
def _editable(path: str, task_id: str) -> Path:
    if _ext(path) in OFFICE:
        raise FilesError("not_yet", NOT_INSIDE)
    p = F._guard(path, task_id)
    if not p.exists():
        raise FilesError("missing", f"There's no file called {p.name}.")
    if p.is_symlink() or not p.is_file():
        raise FilesError("refused", "That isn't a plain file, so I left it.")
    if p.stat().st_size > TEXT_EDIT_MAX:
        raise FilesError("refused", f"{p.name} is too big for me to edit.")
    raw = p.read_bytes()
    if b"\x00" in raw[:8192]:
        raise FilesError("not_yet", NOT_INSIDE)
    return p


def _text_of(p: Path) -> str:
    try:
        return p.read_text("utf-8", errors="strict")
    except UnicodeDecodeError as e:
        raise FilesError("not_yet", NOT_INSIDE) from e


def text_replace(path: str, old: str, new: str, task_id: str, all: bool = True) -> dict:
    if not old:
        raise FilesError("invalid", "There's nothing to replace.")
    p = _editable(path, task_id)
    text = _text_of(p)
    count = text.count(old)
    if not count:
        raise FilesError("nothing", f"“{old}” isn't in {p.name}, so I left it.")
    out = F.write_text(str(p), text.replace(old, new) if all else text.replace(old, new, 1), task_id)
    out["count"] = count if all else 1
    return out


def text_append(path: str, text: str, task_id: str) -> dict:
    p = _editable(path, task_id)
    cur = _text_of(p)
    sep = "" if not cur or cur.endswith("\n") else "\n"
    return F.write_text(str(p), cur + sep + text + "\n", task_id)


def text_create(path: str, text: str, task_id: str, overwrite: bool = False) -> dict:
    if _ext(path) in OFFICE:
        raise FilesError("not_yet", NOT_INSIDE)
    p = F._guard(path, task_id)
    if os.path.lexists(p):
        if not overwrite:
            raise FilesError("exists", f"{p.name} is already there, so I left it.")
        _editable(str(p), task_id)
    made = F._make_parents(p.parent, task_id) if not p.parent.exists() else []
    out = F.write_text(str(p), text + ("\n" if text and not text.endswith("\n") else ""), task_id)
    out["made"] = made
    return out


# -- pictures (new files; originals untouched) --------------------------------------------------------------------
def _image(src: str, task_id: str):
    from PIL import Image

    p = F._guard(src, task_id, anywhere=True)
    if _ext(p) in ("heic", "heif"):
        raise FilesError("not_yet", "I can't read HEIC pictures yet.")
    try:
        im = Image.open(p)
        im.load()
    except Exception as e:  # noqa: BLE001: not a picture Pillow reads
        raise FilesError("failed", f"I couldn't open {p.name} as a picture.") from e
    return p, im


def _save(im, out: Path, fmt: str, task_id: str) -> dict:
    out = F.free_name(out)
    F._guard(out, task_id)
    if IMAGE_SAVE[fmt] == "JPEG" and im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    try:
        im.save(out, IMAGE_SAVE[fmt])
    except OSError as e:
        raise FilesError("failed", f"I couldn't save {out.name}.") from e
    return _created(out)


def image_convert(src: str, fmt: str, task_id: str) -> dict:
    fmt = fmt.lower()
    if fmt not in IMAGE_SAVE:
        raise FilesError("not_yet", f"I can't make {fmt.upper()} pictures yet.")
    p, im = _image(src, task_id)
    if _ext(p) == fmt or (_ext(p), fmt) in (("jpeg", "jpg"), ("jpg", "jpeg")):
        raise FilesError("nothing", f"{p.name} is already a {fmt.upper()}.")
    return _save(im, p.with_suffix("." + fmt), fmt, task_id)


def image_resize(src: str, value: float, unit: str, task_id: str) -> dict:
    p, im = _image(src, task_id)
    w, h = im.size
    if unit == "%":
        k = value / 100.0
    else:
        k = value / max(w, h)
    if not 0.01 <= k <= 4:
        raise FilesError("invalid", "That size doesn't look right.")
    out = im.resize((max(1, round(w * k)), max(1, round(h * k))))
    fmt = _ext(p) if _ext(p) in IMAGE_SAVE else "png"
    return _save(out, p.with_name(f"{p.stem} (resized).{fmt}"), fmt, task_id)


def image_rotate(src: str, degrees: int, task_id: str) -> dict:
    p, im = _image(src, task_id)
    out = im.rotate(-int(degrees), expand=True)  # clockwise, as people say it
    fmt = _ext(p) if _ext(p) in IMAGE_SAVE else "png"
    return _save(out, p.with_name(f"{p.stem} (rotated).{fmt}"), fmt, task_id)


# -- PDFs (new files; originals untouched) ------------------------------------------------------------------------
def pdf_merge(srcs: list[str], out: str, task_id: str) -> dict:
    from pypdf import PdfReader, PdfWriter

    if len(srcs) < 2:
        raise FilesError("invalid", "Merging needs at least two PDFs.")
    w = PdfWriter()
    pages = 0
    for s in srcs:
        p = F._guard(s, task_id, anywhere=True)
        try:
            for page in PdfReader(str(p)).pages:
                w.add_page(page)
                pages += 1
        except Exception as e:  # noqa: BLE001
            raise FilesError("failed", f"I couldn't read {p.name}.") from e
    o = F.free_name(Path(F.folders._lexical(out)))
    F._guard(o, task_id)
    with open(o, "xb") as fh:
        w.write(fh)
    rec = _created(o)
    rec.update(count=len(srcs), pages=pages)
    return rec


def pdf_split(path: str, dest: str | None, task_id: str) -> dict:
    from pypdf import PdfReader, PdfWriter

    p = F._guard(path, task_id, anywhere=True)
    try:
        reader = PdfReader(str(p))
        n = len(reader.pages)
    except Exception as e:  # noqa: BLE001
        raise FilesError("failed", f"I couldn't read {p.name}.") from e
    if n > 500:
        raise FilesError("refused", f"{p.name} has {n} pages: more than I split in one go.")
    d = F.free_name(Path(F.folders._lexical(dest)) if dest else p.with_name(f"{p.stem} pages"))
    F._guard(d, task_id)
    d.mkdir(parents=False)
    try:
        for i, page in enumerate(reader.pages, 1):
            w = PdfWriter()
            w.add_page(page)
            with open(d / f"{p.stem} page {i}.pdf", "xb") as fh:
                w.write(fh)
    except Exception as e:  # noqa: BLE001
        shutil.rmtree(d, ignore_errors=True)
        raise FilesError("failed", "I couldn't split that PDF.") from e
    rec = _created(d)
    rec.update(count=n)
    return rec


# -- duplicates (hashes computed here; nothing changes) ---------------------------------------------------------
def duplicates(path: str, task_id: str) -> dict:
    base = F._guard(path, task_id, anywhere=True)
    by_size: dict[int, list[Path]] = {}
    seen = 0
    for d, ds, ns in links.walk(base):
        ds[:] = [x for x in ds if not x.startswith(".") and not F.folders.never(Path(d) / x)]
        for n in ns:
            if seen >= HASH_FILES_MAX:
                break
            p = Path(d) / n
            if n.startswith(".") or p.is_symlink():
                continue
            try:
                size = p.stat().st_size
            except OSError:
                continue
            seen += 1
            if size:
                by_size.setdefault(size, []).append(p)
    groups = []
    for size, ps in by_size.items():
        if len(ps) < 2:
            continue
        by_hash: dict[str, list[Path]] = {}
        for p in ps:
            h = hashlib.sha256()
            try:
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
            except OSError:
                continue
            by_hash.setdefault(h.hexdigest(), []).append(p)
        for same in by_hash.values():
            if len(same) > 1:
                same.sort(key=lambda x: (x.stat().st_mtime, len(str(x))))  # the oldest first: the one to keep
                groups.append({"size": size, "paths": [str(x) for x in same]})
    groups.sort(key=lambda g: -g["size"] * (len(g["paths"]) - 1))
    extra = sum(len(g["paths"]) - 1 for g in groups)
    wasted = sum(g["size"] * (len(g["paths"]) - 1) for g in groups)
    return {"groups": groups[:200], "total_groups": len(groups), "extra": extra, "bytes": wasted, "folder": str(base)}
