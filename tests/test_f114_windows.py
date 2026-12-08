"""F114: the Windows failures on main."""

from __future__ import annotations

import os
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows")


def test_listing_resolves_only_the_links(tmp_path, monkeypatch):
    """Resolving every entry made a folder of 10,000 files take 50 s. Only a link or a junction needs it."""
    import _winapi

    from backend.companion import folders
    from backend.companion.platform import files as F

    big, keys = tmp_path / "home" / "Big", tmp_path / "home" / ".ssh"
    for d in (big, keys):
        d.mkdir(parents=True)
    for i in range(300):
        (big / f"f{i}.txt").write_bytes(b"")
    _winapi.CreateJunction(str(keys), str(big / "innocent"))  # a junction to the keys must still be left out
    resolved = []
    real = os.path.realpath
    monkeypatch.setattr(folders.os.path, "realpath", lambda p, *a, **kw: resolved.append(p) or real(p, *a, **kw))
    out = F.list_dir(str(big), "t", anywhere=True)
    assert out["total"] == 300 and "innocent" not in [e["name"] for e in out["entries"]]
    assert len(resolved) < 30, len(resolved)
