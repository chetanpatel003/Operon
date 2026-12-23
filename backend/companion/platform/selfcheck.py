"""Phase 8: the bundled backend's smoke check for Files' Python parts
(`oculiz-backend --self-check files`): one PDF merge (pypdf), one picture
convert (Pillow), one memory read (psutil), in a temp folder that is removed
after; on a Mac, also that each permission can be read (a framework missing
from the bundle makes it unreadable), whatever it is set to. Nothing is opened and no server starts. Prints one JSON line."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path


def files_check() -> int:
    out: dict = {}
    tmp = Path(tempfile.mkdtemp(prefix="oculiz-selfcheck-"))
    try:
        from pypdf import PdfReader, PdfWriter

        for n in ("a", "b"):
            w = PdfWriter()
            w.add_blank_page(72, 72)
            with open(tmp / f"{n}.pdf", "wb") as fh:
                w.write(fh)
        m = PdfWriter()
        for n in ("a", "b"):
            for page in PdfReader(str(tmp / f"{n}.pdf")).pages:
                m.add_page(page)
        with open(tmp / "merged.pdf", "wb") as fh:
            m.write(fh)
        out["pdf_merge"] = len(PdfReader(str(tmp / "merged.pdf")).pages) == 2
    except Exception as e:  # noqa: BLE001
        out["pdf_merge"] = f"failed: {type(e).__name__}"
    try:
        from PIL import Image

        Image.new("RGB", (8, 8), (200, 10, 10)).save(tmp / "x.png")
        Image.open(tmp / "x.png").convert("RGB").save(tmp / "x.jpg", "JPEG")
        out["image_convert"] = Image.open(tmp / "x.jpg").format == "JPEG"
    except Exception as e:  # noqa: BLE001
        out["image_convert"] = f"failed: {type(e).__name__}"
    try:
        from . import system

        mem = system.memory()
        out["memory_read"] = mem["total"] > 0
    except Exception as e:  # noqa: BLE001
        out["memory_read"] = f"failed: {type(e).__name__}"
    if sys.platform == "darwin":
        try:
            from .. import macos

            unread = [k for k, v in macos.permissions().items() if v in (None, "unknown")]
            out["permissions_read"] = not unread or f"failed: {', '.join(unread)}"
        except Exception as e:  # noqa: BLE001
            out["permissions_read"] = f"failed: {type(e).__name__}"
    shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({"files_self_check": out}))
    return 0 if all(v is True for v in out.values()) else 1
