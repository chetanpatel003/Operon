"""Chetan's run (15 Dec 2026, 19:42): "close this tab" was labelled ask ("Which tab…?") twice, so nothing closed. "This
tab / window / page / app" means the one in front: the intent call routes it to Files, whose `oculiz tab close` closes
the front browser's tab (its own AppleScript, or cmd+w). The AI decides; the prompts say so."""

from __future__ import annotations

from backend.companion import intent_call


def test_the_intent_prompt_says_this_means_the_one_in_front():
    s = intent_call.SYSTEM
    assert '"This tab/window/page/app" is the one in front: never ask which.' in s
    assert '"go back on this page" -> {"task": "new", "lane": "files"' in s
    assert '"close this tab" ->' not in s  # the eval's own words aren't an example (the eval checks the rule)


def test_the_files_prompt_maps_close_this_tab():
    from backend.companion.terminal import prompt

    text = prompt.system("bash", "/Users/demo")
    assert '"this tab/window" is the front one: oculiz tab close / window close, never ask which' in text


def test_the_prompts_stay_under_their_caps():
    from backend.companion.trace import estimate_tokens

    assert estimate_tokens(len(intent_call.SYSTEM)) < 950  # 900 until 18 Dec: live questions + lists in answers added ~27


def test_the_eval_has_the_live_case():
    from router_eval import run

    s = {x["id"]: x for x in run.load_scripts()}
    assert s["this_tab"]["turns"][0] == {"words": "close this tab", "task": "A", "lane": "files"}
