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


# -- F69: the step finder never skips a step ---------------------------------------------------------
def test_f69_the_saved_dl_save_desktop_reply_asks_the_model_before_save():
    """It used to jump from the file name straight to Save: step 2's text ("Choose Desktop as
    the save location") names Save, which step 3 ("Click Save") names too. Now it asks the model."""
    [r] = ge.run_tasks("replay", ["dl-save-desktop"], replies="live-oculiz-flash-lite-tip")
    assert r.status != "wrong_target" and not any(not t["ok"] for t in r.targets)
    assert r.find_paths.get("name", 0) == 0 and r.model_calls >= 2


def test_f69_a_control_a_later_step_names_is_never_taken_by_name():
    from types import SimpleNamespace

    from backend.companion import guide_find

    save = {"id": 1, "name": "Save", "kind": "button", "enabled": True, "state": []}
    g = SimpleNamespace(skill=None, handed_step=None, target_fp=None, current=1,
                        plan=["Name it", "Choose Desktop as the save location", "Click Save"])
    assert guide_find.local_step(g, None, [save]) is None  # asks the model
    g.current = 2
    script, path, c, _ = guide_find.local_step(g, None, [save])  # Save is step 3's own: by name
    assert path == "name" and c is save
