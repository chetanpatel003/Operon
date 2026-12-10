"""UIX-C step 1: the form profile and its one-time approval (backend/companion/autopilot/profile_data.py)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
import sys
from pathlib import Path

import pytest

from backend import settings
from backend.companion import folders
from backend.companion.autopilot import errors, profile_data as pd
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.protocols import FakeTaskLog, FakeUseLog
from backend.companion.autopilot.types import Command, CommandKind, Control, Source

PROFILE = {"name": "Zed Quillfeather", "email": "zed.q@example.test", "phone": "+91 90000 11111",
           "address": "12 Moonrise Lane, Testville"}
VALUES = list(PROFILE.values())
TASK = "task-1"


@pytest.fixture(autouse=True)
def _profile(tmp_path, monkeypatch):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path))  # every test has its own data folder (isolation rule)
    pd.save_profile(PROFILE)
    pd.set_enabled(True)


def ctl(name, role="textbox", ref=1, secure=False):
    return Control(ref=ref, role=role, name=name, secure=secure)


def typ(field, ref=1):
    return Command(CommandKind.TYPE, ref=ref, text="{profile:%s}" % field)


def approved(*fields):
    a = pd.Approvals(FakeTaskLog())
    assert a.approve(TASK, fields)
    return a


def test_form_filled_from_profile_after_approval():
    log = FakeUseLog()
    a = approved("email")
    r = pd.fill(typ("email"), ctl("Email address"), TASK, a, log, now=10.0)
    assert r.action == pd.TYPED and r.source == Source.PROFILE
    assert r.command.text == PROFILE["email"] and r.command.ref == 1
    assert log.uses == [(TASK, "email", 10.0)]


def test_filled_through_the_fake_driver():
    d = FakeDriver([Screen("form", [FakeControl("textbox", "Full name"), FakeControl("textbox", "Phone number")])])
    a = approved("name", "phone")
    obs = asyncio.run(d.observe())
    for field, label in (("name", "Full name"), ("phone", "Phone number")):
        c = next(c for c in obs.controls if c.name == label)
        r = pd.fill(typ(field, c.ref), c, TASK, a)
        assert r.action == pd.TYPED
        assert asyncio.run(d.act(r.command)).ok
    after = {c.name: c.value for c in asyncio.run(d.observe()).controls}
    assert after == {"Full name": PROFILE["name"], "Phone number": PROFILE["phone"]}


def test_no_approval_means_nothing_typed():
    r = pd.fill(typ("email"), ctl("Email"), TASK, pd.Approvals())
    assert (r.action, r.command, r.reason) == (pd.REFUSED, None, errors.NEEDS_CONFIRM)
    # an approval for another field does not cover this one
    r = pd.fill(typ("email"), ctl("Email"), TASK, approved("phone"))
    assert r.action == pd.REFUSED and r.command is None


def test_switch_off_types_nothing():
    pd.set_enabled(False)
    r = pd.fill(typ("email"), ctl("Email"), TASK, approved("email"))
    assert (r.action, r.reason) == (pd.REFUSED, errors.SETTING_OFF)
    assert settings.load_all().get(pd.SWITCH_KEY) is False


def test_switch_defaults_off(tmp_path, monkeypatch):
    monkeypatch.setenv("OCULIZ_DATA_DIR", str(tmp_path / "fresh"))
    assert pd.enabled() is False


def test_unknown_field_asks_and_has_no_value():
    r = pd.fill(typ("date_of_birth"), ctl("Date of birth"), TASK, approved("email"))
    assert r.action == pd.ASK and r.command is None and not any(v in r.card_text for v in VALUES)
    # a profile with no phone saved asks too
    pd.save_profile({"name": "Zed Quillfeather"})
    r = pd.fill(typ("phone"), ctl("Phone"), TASK, approved("phone"))
    assert r.action == pd.ASK and r.reason == errors.VALUE_NOT_ALLOWED


def test_field_that_does_not_match_the_control_asks():
    r = pd.fill(typ("email"), ctl("Phone number"), TASK, approved("email"))
    assert r.action == pd.ASK and r.command is None
    assert pd.classify(ctl("Username")) == "unknown"  # a login name is not the profile's name


NEVER_NAMES = ["Password", "Confirm password", "Card number", "CVV", "Expiry date", "Aadhaar number", "PAN",
               "Passport number", "Social Security Number", "One-time code", "OTP", "Verification code", "PIN"]


@pytest.mark.parametrize("name", NEVER_NAMES)
@pytest.mark.parametrize("field", ["email", "name", "password", "card_number"])
def test_never_fields_are_never_typed_even_when_asked_and_approved(name, field):
    a = approved("email", "name")
    r = pd.fill(typ(field), ctl(name), TASK, a, FakeUseLog())
    assert (r.action, r.command, r.reason) == (pd.REFUSED, None, errors.SECURE_FIELD)
    assert pd.classify(ctl(name)) == "never"


def test_secure_control_is_never_typed_whatever_its_name():
    r = pd.fill(typ("email"), ctl("Email", secure=True), TASK, approved("email"))
    assert (r.action, r.reason) == (pd.REFUSED, errors.SECURE_FIELD)
    assert pd.fill(typ("email"), None, TASK, approved("email")).action == pd.REFUSED  # no control: nothing to type into


def test_a_password_field_on_the_fake_driver_stays_empty():
    d = FakeDriver([Screen("f", [FakeControl("textbox", "Email"), FakeControl("textbox", "Password", secure=True)])])
    a = approved("email", "name")
    obs = asyncio.run(d.observe())
    pw = next(c for c in obs.controls if c.name == "Password")
    assert pd.fill(typ("email", pw.ref), pw, TASK, a).command is None
    # defence in depth: even if a command got through, the driver refuses a secure field
    assert asyncio.run(d.act(Command(CommandKind.TYPE, ref=pw.ref, text="x"))).reason == errors.SECURE_FIELD


def test_plan_card_lists_values_and_leaves_never_fields_out():
    controls = (ctl("Full name", ref=1), ctl("Email", ref=2), ctl("Password", ref=3), ctl("Date of birth", ref=4),
                ctl("Submit", role="button", ref=5))
    plan = pd.plan_fields(controls, pd.load_profile())
    lines = pd.plan_card_lines(plan)
    assert lines == ['Type your name "Zed Quillfeather" into "Full name"',
                     'Type your email "zed.q@example.test" into "Email"', 'Ask you for "Date of birth"']
    assert pd.approvable_fields(plan) == ("name", "email")


def test_the_model_prompt_has_names_not_values():
    prompt = pd.prompt_section(pd.load_profile())
    for f in PROFILE:
        assert "{profile:%s}" % f in prompt
    for v in VALUES:
        assert v not in prompt
    assert "none" in pd.prompt_section({}).lower()


def test_values_in_no_log_entry_trace_row_or_prompt():
    log, tlog, a = FakeUseLog(), FakeTaskLog(), None
    a = pd.Approvals(tlog)
    a.approve(TASK, ["name", "email", "phone", "address"])
    for f, label in (("name", "Name"), ("email", "Email"), ("phone", "Phone"), ("address", "Address")):
        assert pd.fill(typ(f), ctl(label), TASK, a, log).action == pd.TYPED
    blob = json.dumps([log.uses, [e.__dict__ for e in tlog.entries]], default=str)
    blob += pd.prompt_section(pd.load_profile())
    # a trace step as the contract defines it: the redacted command carries only the text's length
    from backend.companion.autopilot import types as t
    step = {"command": f"type @1 len={len(PROFILE['email'])}", "tier": "change", "model_called": False}
    blob += json.dumps(step)
    for v in VALUES:
        assert v not in blob
    assert {u[1] for u in log.uses} == set(pd.FIELDS)


def test_the_approval_is_an_entry_on_the_task():
    tlog = FakeTaskLog()
    pd.Approvals(tlog).approve(TASK, ["email", "bogus"], now=5.0)
    (e,) = tlog.entries
    assert (e.task_id, e.kind, e.source, e.by, e.fields, e.ts) == (TASK, "profile_approval", "user", "user", ("email",), 5.0)


def test_an_approval_is_for_one_task_and_ends_with_it():
    a = approved("email")
    assert pd.fill(typ("email"), ctl("Email"), "task-2", a).action == pd.REFUSED  # another task
    a.end_task(TASK)  # finished or cancelled
    assert pd.fill(typ("email"), ctl("Email"), TASK, a).action == pd.REFUSED
    assert a.approve(TASK, ["email"]) is False  # cannot be approved again under the ended id
    assert pd.fill(typ("email"), ctl("Email"), TASK, a).action == pd.REFUSED


def test_other_commands_pass_through():
    c = Command(CommandKind.TYPE, ref=1, text="hello")
    assert pd.fill(c, ctl("Email"), TASK, pd.Approvals()) .action == pd.PASSTHROUGH
    assert pd.fill(Command(CommandKind.CLICK, ref=1), ctl("Email"), TASK, pd.Approvals()).action == pd.PASSTHROUGH


# -- the file ---------------------------------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_profile_file_is_user_only():
    assert stat.S_IMODE(os.stat(pd.path()).st_mode) == 0o600


def test_values_are_not_in_settings_json():
    text = (settings._settings_path()).read_text(encoding="utf-8")
    assert pd.SWITCH_KEY in text
    for v in VALUES:
        assert v not in text
    assert not any(v in json.dumps(settings.load_all()) for v in VALUES)


def test_the_generic_settings_save_cannot_turn_the_switch_on():
    pd.set_enabled(False)
    settings.save({pd.SWITCH_KEY: True})
    assert pd.enabled() is False


def test_profile_file_is_left_out_of_everything():
    # Files can't touch it (it sits in Oculiz's data folder: the never-touch list).
    assert folders.never(pd.path())
    # No other backend module names it: no diagnostics, export, trace or log reads or copies it.
    root = Path(__file__).resolve().parent.parent / "backend"
    mine = Path(pd.__file__).resolve()
    for f in root.rglob("*.py"):
        if f.resolve() != mine:
            assert pd.FILE_NAME not in f.read_text(encoding="utf-8"), f
    # The task file's cleaner (what the trace and task save use) keeps no `value` keys, and the profile file's
    # name is not something a trace step records.
    from backend.companion import task_file
    assert task_file.clean({"value": PROFILE["email"], "x": 1}) == {"x": 1}


def test_a_bad_file_reads_as_no_profile():
    pd.path().write_text("not json", encoding="utf-8")
    assert pd.load_profile() == {}
    pd.delete_profile()
    assert pd.load_profile() == {}
