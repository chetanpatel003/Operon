"""Part F (fix/goodbye-words): "it's alright (thanks)", "that's alright/ok", "no worries", "no problem" end a spoken
conversation (the bye shortcut), as "okay thanks" does. Anything more after them is a request, not a goodbye."""

from __future__ import annotations

import pytest

from backend.companion import intent, router

BYE = ["it's alright", "it's alright thanks", "it's all right", "its alright", "that's alright", "that's ok",
       "thats okay", "that's okay, thanks", "no worries", "no worries, thanks oculiz", "no problem",
       "no problem, thanks", "No problem!", "it's fine", "it's okay"]
NOT_BYE = ["no problem with my wifi, but the printer won't print", "it's alright to delete this?",
           "that's ok, now open excel", "no worries, can you also tidy my downloads", "is it alright if I close this",
           "what's the problem with this file"]


@pytest.mark.parametrize("text", BYE)
def test_these_end_the_conversation(text):
    assert intent.is_done(text)
    sc = router.shortcut(router.Request(text=text, voice=True))
    assert sc is not None and sc.name == "bye"


@pytest.mark.parametrize("text", NOT_BYE)
def test_more_words_after_them_are_a_request(text):
    assert not intent.is_done(text)
