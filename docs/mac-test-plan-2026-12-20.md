# Mac test plan: 20 December (voice answers, conversation, takeover)

This is for Chetan, after pulling and building on a Mac. It covers the commits on top of `b3230af` (PR 105).

All of it is shared Python and overlay JavaScript, and none of it is behind the platform layer. It needs no new Mac code. The Mac uses the same recorder, card routes and takeover watch as Windows.

Build the way `BUILDING-ON-MACOS.md` says. Then open the app from the build.

## Part A: automatic tests

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_card_answer_not_takeover.py \
  tests/test_choice_by_voice.py tests/test_hands_free_mic.py tests/test_confirm_by_voice.py \
  tests/test_open_before_first_look.py tests/test_click_at_gate_kind.py tests/test_desktop_driver.py
```

All of these should pass on the Mac.

## Part B: checks in the real app

Run these with the microphone allowed and Voice replies either on or off. Both should behave the same.

| # | Do this | Expect |
|---|---|---|
| B1 | Say "open doom on Wikipedia". When the card asks "Doctor Doom or Avengers: Doomsday", **click** a choice, moving the mouse to it as normal | The page opens. Oculiz does **not** say "Stopped." Moving to and clicking Oculiz's own card is not a takeover. |
| B2 | The same request. When the card appears, **say** "Dr. Doom" with no key held | The card closes and the Doctor Doom page opens. "Doomsday" picks the other choice, "the second one" works too, and "neither" cancels. |
| B3 | The same request. When the card appears, say "okay", or talk to someone else in the room | The card stays up. Room talk never picks a choice. |
| B4 | **Type** the same request instead of saying it | The choice card does not listen. A typed request is answered by clicking. |
| B5 | Hold the talk key on any confirm card and say "yes" | It confirms. Before this fix, the talk-key answer failed on every card. |
| B6 | Make a request whose card needs a plain yes, such as submitting a local test form | Saying "confirm" or "go ahead" with no key confirms it. "Okay", "sure" and "yeah" do **not**. |
| B7 | Ask a question by voice, for example "what's the capital of France" | After the answer, Oculiz listens again ("Go on, I'm listening") **with Voice replies off too**. If you stay quiet for 8 s it stops listening and leaves the answer up. "Okay, thanks" ends it. |
| B8 | Settings → Companion | "Keep the conversation going" can be switched on and off with Voice replies off. Before this change it was greyed out. |
| B9 | During a running task, really grab the mouse a few seconds after answering a card | It still stops. The takeover watch only pauses while a card is up and for 1.5 s after it is answered. |
| B10 | In a task that types into a web form and then submits, let it click into a field by pixel | There is no "irreversible" card for the field click. Only Submit or Send asks. |

## What changed, in short

- **Takeover:** answering Oculiz's own card is never "you took over". The watch pauses while a card is up and for 1.5 s after it is answered. The driving bar doesn't count as a card.
- **Choice cards by voice:** on a card from a spoken request, or during a conversation, the user can say the choice. With no key held the words must be almost only the choice; with the talk key held a longer sentence works.
  - The answer must be one the card takes.
  - The file picker stays click-only, and so does a choice that acts by itself (the terminal's "Empty the Trash").
- **Keyless confirm:** only "yes", "confirm", "confirmed" or "go ahead" (or "no", "cancel", "stop", "don't") count. On Windows, live, a card confirmed itself from room noise.
- **Talk-key answers:** `routes.confirm_voice` crashed on every real recording (`if audio` on a numpy array).
- **Conversation:** it no longer needs Voice replies. After a spoken turn, Oculiz listens again.
- **Opening a site before the first look:** an open from the code's own Wikipedia lookup crashed Check, so it always asked, and the card read `Click ""?`. Separately, "Wikipedia," with a comma never counted as naming the site.
- **Hands-free mic:** the mic closes on an error, and a silent room never confirms.
