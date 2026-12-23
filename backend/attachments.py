"""What an uploaded file says, for the chat's AI (live, 23 Dec: a PDF uploaded with "summarise this" reached the AI as
the file's raw bytes read as text, and it answered that it couldn't read it).

Every upload is kept as the file itself (hub.lib_save); its words are read here, on the backend, the same way on
Windows and Mac: PDF (pypdf), Word, Excel and PowerPoint (officefiles.py), anything else as text when it is text.
"""

from __future__ import annotations

from pathlib import Path

MAX_CHARS = 60_000  # about 15k tokens: a long report reaches the AI whole, a book is cut (and the AI is told)
MAX_PDF_PAGES = 200
MAX_SCAN_PAGES = 5  # a scanned PDF's first pages go to the AI as pictures (it reads them, as a person would)
MAX_SCAN_BYTES = 3_500_000
TEXT_EXTS = frozenset({"txt", "md", "markdown", "csv", "tsv", "json", "xml", "html", "htm", "log", "py", "js", "ts",
                       "css", "yaml", "yml", "ini", "toml", "sql", "rtf", "srt", "vtt"})
OFFICE_EXTS = frozenset({"docx", "xlsx", "xlsm", "pptx"})


def readable(name: str) -> bool:
    """Files whose words this module can read."""
    ext = _ext(name)
    return ext == "pdf" or ext in OFFICE_EXTS or ext in TEXT_EXTS


def _ext(name: str) -> str:
    return str(name).rsplit(".", 1)[-1].lower() if "." in str(name) else ""


def text_of(path: Path, name: str = "") -> dict:
    """{"text", "truncated", "note"}: the file's words, or "" with a note saying why there are none."""
    ext = _ext(name or path.name)
    try:
        if ext == "pdf":
            text, pages = _pdf(path)
            if not text.strip():
                scans = _scans(path)
                more = f" Only the first {len(scans)} of its {pages} pages are shown." if scans and pages > len(scans) else ""
                return {"text": "", "truncated": bool(more), "images": scans,
                        "note": (f"This PDF is scanned pages, attached as pictures: read them.{more}" if scans else
                                 f"This PDF ({pages} pages) has no text to read: it is probably scanned pictures.")}
        elif ext in OFFICE_EXTS:
            from .companion import officefiles

            text = officefiles.office_text(path, MAX_CHARS + 1)
        elif ext in ("doc", "xls", "ppt"):
            return {"text": "", "truncated": False, "note": f"Old .{ext} files can't be read yet: save it as .{ext}x "
                                                            "(Word, Excel or PowerPoint: Save As) and upload that."}
        else:
            data = path.read_bytes()
            if b"\x00" in data[:4096]:
                return {"text": "", "truncated": False,
                        "note": f"A .{ext or 'binary'} file can't be read: only its name came through."}
            text = data.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001: a damaged or password-protected file
        return {"text": "", "truncated": False, "note": f"I couldn't read {name or path.name}: it may be damaged or "
                                                       "password-protected."}
    cut = len(text) > MAX_CHARS
    return {"text": text[:MAX_CHARS], "truncated": cut, "note": "Only the first part was read: the file is long." if cut
            else ""}


def _scans(path: Path) -> list[str]:
    """The picture on each of a scanned PDF's first pages, base64 (JPEG/PNG as stored), for the AI to read."""
    import base64

    from pypdf import PdfReader

    out, size = [], 0
    try:
        for page in PdfReader(str(path)).pages[:MAX_SCAN_PAGES]:
            imgs = sorted(page.images, key=lambda im: len(im.data), reverse=True)
            if not imgs:
                continue
            im = imgs[0]  # the scan is the page's biggest picture
            data = im.data
            if not data.startswith((b"\xff\xd8", b"\x89PNG")):
                try:
                    import io

                    buf = io.BytesIO()
                    im.image.convert("RGB").save(buf, "JPEG", quality=85)
                    data = buf.getvalue()
                except Exception:  # noqa: BLE001
                    continue
            size += len(data)
            if size > MAX_SCAN_BYTES:
                break
            out.append(base64.b64encode(data).decode())
    except Exception:  # noqa: BLE001
        return out
    return out


def _pdf(path: Path) -> tuple[str, int]:
    from pypdf import PdfReader

    r = PdfReader(str(path))
    out, size = [], 0
    for i, page in enumerate(r.pages[:MAX_PDF_PAGES], 1):
        t = page.extract_text() or ""
        out.append(f"[page {i}]\n{t}")
        size += len(t)
        if size > MAX_CHARS:
            break
    return ("\n".join(out) if size else ""), len(r.pages)
