"""F67 (phase 7.2): Guide stops at the user's goal. The prompt says so, and
the eval scores the saved live bf-name reply (which went on from Full name
to Email) as a wrong target, while the reference reply (Full name, then
done) passes. Task definitions accept the optional orders (fi-search,
dl-save-*, bf-submit). Offline: saved replies only, no model call."""

from __future__ import annotations

import guide_eval as ge
from backend.companion import prompt


def test_the_guide_prompt_says_stop_at_the_goal():
    s = prompt.SYSTEM if hasattr(prompt, "SYSTEM") else ""
    text = s or open(prompt.__file__, encoding="utf-8").read()
    assert "Stop at their goal (F67)" in text
    assert "Never go on to other fields, Submit, Save or Send they didn't ask for" in text
    assert "1-10 short steps for exactly what they asked" in text


def test_the_live_bf_name_reply_that_goes_on_to_email_is_wrong():
    [r] = ge.run_tasks("replay", ["bf-name"], replies="live-oculiz-flash-lite-tip")
    assert r.status == "wrong_target" and r.targets[0]["ok"] and not r.targets[1]["ok"]


def test_the_reference_bf_name_reply_stops_and_passes():
    [r] = ge.run_tasks("replay", ["bf-name"])
    assert r.status == "ok" and r.success


def test_fi_search_may_point_at_the_search_field_after_search():
    [r] = ge.run_tasks("replay", ["fi-search"], replies="live-oculiz-flash-lite-tip")
    assert r.status == "ok" and [t["as"] for t in r.targets][:2] == ["step", "optional"]


def test_dl_save_desktop_may_name_the_file_first():
    [r] = ge.run_tasks("replay", ["dl-save-desktop"], replies="live-oculiz-flash-lite-tip")
    assert r.targets[0] == {"step": 1, "ok": True, "as": "optional"}


def test_dl_save_named_may_choose_where_before_save():
    [r] = ge.run_tasks("replay", ["dl-save-named"], replies="live-oculiz-flash-lite-tip")
    assert [t["as"] for t in r.targets][:2] == ["step", "optional"]


def test_bf_submit_accepts_every_field_before_submit_and_the_budget_counts_them():
    t = {x["id"]: x for x in ge.load_tasks()}["bf-submit"]
    names = {e["name"] for o in t["optional"] for e in o["expect"]}
    assert {"Full name", "Email", "Phone", "T-shirt size", "Send me updates"} <= names
    [r] = ge.run_tasks("replay", ["bf-submit"], replies="live-oculiz-flash-lite-tip")
    assert r.status != "budget"  # four optional fields taken: the turn budget allowed for them
