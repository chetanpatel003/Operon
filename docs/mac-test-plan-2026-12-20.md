# Mac test plan: 20 December (voice answers, conversation, takeover)

This is for Chetan, after pulling and building on a Mac. It covers the commits on top of `b3230af` (PR 105).

All of it is shared Python and overlay JavaScript, and none of it is behind the platform layer. It needs no new Mac code. The Mac uses the same recorder, card routes and takeover watch as Windows.

Build the way `BUILDING-ON-MACOS.md` says. Then open the app from the build.

## Part A: automatic tests

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_card_answer_not_takeover.py \
  tests/test_choice_by_voice.py tests/test_hands_free_mic.py tests/test_confirm_by_voice.py \
  tests/test_open_before_first_look.py tests/test_click_at_gate_kind.py tests/test_desktop_driver.py \
  tests/test_send_once.py tests/test_pointer_every_display.py tests/test_p9_media.py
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

### Later on 20 Dec: send a screenshot to someone

| # | Do this | Expect |
|---|---|---|
| B11 | With a web page in front, say "take a screenshot of this page, save it in my Downloads folder and send it to Chetan on WhatsApp" | The screenshot is saved in **Downloads**, not on the Desktop. The reply names it in quotes. The picture is on the clipboard: try Cmd+V in Notes. |
| B12 | Same task, continued | Oculiz opens Chetan's chat, pastes the picture (no Attach, no file picker) and asks **one** card: "Send it to Chetan … now?". Say "yeah, confirm" or click Confirm: it sends, with no more cards. |
| B13 | Same, but say "no" on the card | Nothing is sent. |
| B14 | Keep quiet on a confirm card for 10 s, then say "confirm" | It is still listening, and it confirms. |
| B15 | With two displays, ask for something on the display without the orb | Oculiz's green pointer shows on that display where it clicks or scrolls, not only on the orb's display. |

Mac-specific code in this round: `macos.set_clipboard_image` uses `osascript` to put the PNG on the clipboard (`«class PNGf»`). Please confirm that Cmd+V pastes it into WhatsApp.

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
- **One yes per send (later on 20 Dec):** attaching a file to something the user's words ask to send no longer asks, in Check (`tiers`) or in the trust gate (`gate.attach_only`). The Send press asks once and names the person. That yes covers the other Send presses in the same app for that task (`approvals.purpose_of`). A click and a click on a point at the same name count as one action. Paying and deleting are still asked about one by one.
- **Screenshots:** saved in the folder the words name (`run.said_folder`, or `oculiz screenshot [window] [FOLDER]`), copied to the clipboard as a picture (`winclip.set_clipboard_image`, `macos.set_clipboard_image`), and reported with the exact name in quotes. The planner pastes the picture into the chat with Ctrl+V, which becomes Cmd+V on the Mac.
- **Voice confirm:** "Yeah, confirm." counts. The card keeps listening until it is answered. A busy mic and a listen that hears nothing are both handled.
- **Pointer on every display:** the overlay that receives the pointer's events relays them to every display (`oc:driving-visual`). Each display draws only the points that fall on it.
