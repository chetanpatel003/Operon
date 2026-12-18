"""UIX-0: the executor's shared types, reason codes and reserved names (docs/ui-executor-design.md)."""

from __future__ import annotations

from types import SimpleNamespace

from backend import settings
from backend.companion import profiles
from backend.companion.autopilot import errors, types as t


def test_tiers_and_limits():
    assert [int(x) for x in (t.Tier.READ, t.Tier.CHANGE, t.Tier.ASK, t.Tier.NEVER)] == [1, 2, 3, 4]
    lim = t.TaskLimits()
    assert (lim.max_steps, lim.max_seconds, lim.max_domains, lim.step_seconds) == (40, 300.0, 3, 60.0)


def test_every_command_kind_says_what_it_needs():
    assert set(t.REQUIRES) == set(t.CommandKind)
    # Freefall parity: ink lines (point, circle, arrow, highlight, clear) draw on Oculiz's overlay, never a driver
    assert t.DRIVER_KINDS == set(t.CommandKind) - {t.CommandKind.SAY, t.CommandKind.ASK, t.CommandKind.DONE} \
        - t.INK_KINDS
    for kind, fields in t.REQUIRES.items():
        for f in fields:
            assert hasattr(t.Command(kind), f)


def test_a_stand_in_expected_change_satisfies_the_protocol():
    # The fields of F120's plan-step meta (commit 9030652, guide_advance.normalize).
    stand_in = SimpleNamespace(expected_change="window_opened", match="Create PivotTable", name="PivotTable")
    assert isinstance(stand_in, t.ExpectedChangeLike)
    cmd = t.Command(t.CommandKind.CLICK, ref=3, expect=stand_in)
    assert cmd.expect.expected_change in t.EXPECTED_CHANGE_KINDS
    assert not isinstance(SimpleNamespace(expected_change="none", match=""), t.ExpectedChangeLike)


def test_every_reason_code_has_a_line_written_by_code():
    codes = {v for k, v in vars(errors).items() if k.isupper() and isinstance(v, str)}
    assert codes == errors.ALL
    assert errors.TO_USER <= errors.ALL
    assert all(errors.line(c) and "_" not in errors.line(c) for c in errors.ALL)  # words, never a code
    assert errors.line("made_up") == "I couldn't do that step."


def test_observation_lookup_and_control_label():
    c = t.Control(ref=12, role="button", name="Search")
    obs = t.Observation(lane=t.Lane.WEB, controls=(c,))
    assert obs.control(12) is c and obs.control(13) is None and c.label == "@12"


def test_the_setting_is_reserved_off_and_cannot_be_saved_yet():
    assert t.SETTING_KEY == "autopilot_enabled" and t.SETTING_DEFAULT is False
    # Only a click turns it on: until UIX-A adds that click-only row, the generic settings save drops the key.
    assert t.SETTING_KEY not in settings._DEFAULTS
    settings.save({t.SETTING_KEY: True})
    assert settings.load().get(t.SETTING_KEY, t.SETTING_DEFAULT) is False


def test_the_profile_name_is_reserved_but_not_routable():
    assert t.PROFILE_NAME in profiles.RESERVED
    assert t.PROFILE_NAME not in profiles.PROFILES
    # UIX-A step 3 (F217): the profile has its tools now (tests/ui_executor/test_uix_profile_tools.py); still not routable.
    assert profiles.tools_of(t.PROFILE_NAME) == profiles.AUTOPILOT.tools


def test_trace_field_names_are_reserved():
    assert t.TRACE_STEP_FIELDS == ("command", "tier", "model_called", "tokens", "cost", "ms")
