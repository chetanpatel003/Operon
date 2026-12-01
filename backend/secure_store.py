"""Small encrypted blobs for secrets too long for the OS credential store.

Windows Credential Manager caps a secret at 2,560 bytes, and OAuth access
tokens (JWTs) plus refresh tokens often exceed that. Those go in a file
under the data dir, encrypted with DPAPI (CryptProtectData) for the current
Windows user — readable only by this user on this machine, the same
protection the credential store itself uses. On other platforms the blob
goes in the OS keyring (no such size limit on macOS Keychain).
"""

from __future__ import annotations

import ctypes
import json
import sys
from ctypes import wintypes

from .paths import data_dir

_KEYRING_SERVICE = "oculiz_secure"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if protect:
        ok = fn(ctypes.byref(blob_in), "Oculiz", None, None, None, 0x1, ctypes.byref(blob_out))  # UI_FORBIDDEN
    else:
        ok = fn(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out))
    if not ok:
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _path(name: str):
    d = data_dir() / "secure"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{name}.bin"


def save(name: str, value: dict) -> None:
    raw = json.dumps(value).encode("utf-8")
    if sys.platform == "win32":
        _path(name).write_bytes(_dpapi(raw, True))
        return
    import keyring

    keyring.set_password(_KEYRING_SERVICE, name, raw.decode("utf-8"))


def load(name: str) -> dict | None:
    try:
        if sys.platform == "win32":
            p = _path(name)
            if not p.exists():
                return None
            return json.loads(_dpapi(p.read_bytes(), False).decode("utf-8"))
        import keyring

        raw = keyring.get_password(_KEYRING_SERVICE, name)
        return json.loads(raw) if raw else None
    except (OSError, ValueError):
        return None


def delete(name: str) -> None:
    if sys.platform == "win32":
        try:
            _path(name).unlink()
        except FileNotFoundError:
            pass
        return
    import keyring

    try:
        keyring.delete_password(_KEYRING_SERVICE, name)
    except Exception:
        pass
