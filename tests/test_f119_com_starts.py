"""F119: COM can start a program, so the program-start guard has to see it.

Office on Windows is started with platform/proc.spawn (Excel and Word themselves, with the user's file); COM only
reaches a window that is already open. The guard from F113 didn't look at COM, so a later Dispatch("Word.Application")
would have started Word unseen. COM objects are now made only in platform/proc.py, from a short list."""

from __future__ import annotations

import textwrap

import pytest

from terminal_guard import direct_starts

PLANTED = textwrap.dedent("""\
    import ctypes
    import comtypes
    import comtypes.client as cc
    import win32com.client
    from win32com.client import Dispatch, gencache
    from win32com import client as wc


    def go(rot, moniker):
        win32com.client.Dispatch("Excel.Application")
        win32com.client.DispatchEx("Word.Application")
        Dispatch("Excel.Application")
        wc.GetObject("C:/x.xlsx")
        cc.CreateObject("Word.Application")
        comtypes.CoCreateInstance("{00020906}")
        gencache.EnsureDispatch("Excel.Application")
        ctypes.windll.shell32.ShellExecuteW(None, "open", "x.exe", None, None, 1)
        rot.GetObject(moniker)          # the Running Object Table: only what is running
        cc.CoGetObject("winmgmts:root/cimv2")
        shell.ShellExecute("x.exe")
        item.InvokeVerb("open")
        item.InvokeVerb("Eject")
""")


def test_the_guard_sees_every_com_start(tmp_path):
    pkg = tmp_path / "backend" / "sneaky"
    pkg.mkdir(parents=True)
    (pkg / "planted.py").write_text(PLANTED, encoding="utf-8")
    assert direct_starts(roots=("backend",), base=tmp_path) == sorted(
        f"backend/sneaky/planted.py:{line}: {what}" for line, what in (
            (10, "win32com.client.Dispatch"), (11, "win32com.client.DispatchEx"), (12, "win32com.client.Dispatch"),
            (13, "win32com.client.GetObject"), (14, "comtypes.client.CreateObject"),
            (15, "comtypes.CoCreateInstance"), (16, "win32com.client.gencache.EnsureDispatch"),
            (17, "ctypes.windll.shell32.ShellExecuteW"), (19, "comtypes.client.CoGetObject"),
            (20, ".ShellExecute"), (21, ".InvokeVerb")))


def test_the_backend_makes_com_objects_only_in_the_platform_layer():
    assert direct_starts() == []


@pytest.mark.parametrize("name", ["Excel.Application", "Word.Application", "WScript.Shell"])
def test_a_program_cant_be_made_through_com(name):
    from backend.companion.platform import proc

    with pytest.raises(ValueError):
        proc.com_object(name)
    with pytest.raises(ValueError):
        proc.com_running(name)
    with pytest.raises(ValueError):
        proc.com_moniker(name)
    with pytest.raises(ValueError):
        proc.com_instance("{00024500-0000-0000-C000-000000000046}", None, 0)


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Office on Windows")
def test_office_on_windows_is_started_through_proc(monkeypatch, tmp_path):
    from backend.companion.platform import office_win, proc

    book = str(tmp_path / "x.xlsx")
    started, seen = [], [[], [book]]
    monkeypatch.setattr(proc, "spawn", lambda argv, **kw: started.append(list(argv)))
    monkeypatch.setattr(office_win.WinOffice, "_exe", lambda self, kind: "C:/Office/EXCEL.EXE")
    monkeypatch.setattr(office_win.WinOffice, "documents", lambda self: seen.pop(0))
    office_win.WinOffice.__new__(office_win.WinOffice).open(book)
    assert started == [["C:/Office/EXCEL.EXE", book]]
