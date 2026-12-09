"""F200: on Windows, "what's connected" and the screen brightness always failed.

WMI objects are late bound, and comtypes can't see their properties or methods as attributes (item.Name raises
NameError), only through Properties_, Methods_ and ExecMethod_. The fakes below behave the same way."""

from __future__ import annotations

import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="WMI")


class _Value:
    def __init__(self, value=None):
        self.Value = value


class _Row:
    def __init__(self, **values):
        self._values = {k: _Value(v) for k, v in values.items()}
        self.ran = []

    def __getattr__(self, name):
        raise NameError(f"Name {name} not found")

    def Properties_(self, name):  # noqa: N802
        return self._values[name]

    def Methods_(self, name):  # noqa: N802
        class Params:
            class InParameters:
                @staticmethod
                def SpawnInstance_():  # noqa: N802
                    return _Row(Timeout=None, Brightness=None)

        return Params

    def ExecMethod_(self, name, args):  # noqa: N802
        self.ran.append((name, args.Properties_("Timeout").Value, args.Properties_("Brightness").Value))


def _wmi(monkeypatch, rows):
    from backend.companion.platform import proc

    class Service:
        def ExecQuery(self, query):  # noqa: N802
            return rows

    monkeypatch.setattr(proc, "com_moniker", lambda name, **kw: Service())


def test_connected_devices_are_read(monkeypatch):
    from backend.companion.platform import health

    _wmi(monkeypatch, [_Row(Name="USB Receiver"), _Row(Name=None), _Row(Name="Headset")])
    assert health._win_devices()[0] == ["USB Receiver", "Headset"]


def test_brightness_is_read_and_set(monkeypatch):
    from backend.companion.platform import recipes

    screen = _Row(CurrentBrightness=70)
    _wmi(monkeypatch, [screen])
    assert recipes._win_brightness() == "70"
    assert recipes._win_brightness("40") == "40"
    assert screen.ran == [("WmiSetBrightness", 1, 40)]
