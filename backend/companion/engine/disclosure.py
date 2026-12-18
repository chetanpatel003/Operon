"""The "What leaves your computer" screen, written by code. Shown in Settings → Engine, and the engine sends nothing
until the user has read it (config.disclosure_seen)."""

from __future__ import annotations

TITLE = "What leaves your computer"

ITEMS = (
    ("Your request", "The words you type or say, sent to Oculiz AI to plan the steps."),
    ("The screen's controls and text",
     "The names of the buttons and fields in the app you're using, and its visible text. Secure fields (passwords, "
     "card numbers, codes) are never read."),
    ("A picture of the screen, sometimes",
     "Only when the screen changed since the last picture, made smaller first (at most 1024 pixels wide). It is used "
     "for that one step and never saved by Oculiz."),
    ("Where it goes", "To Oculiz AI's server, which passes it to Google Gemini or a paid model that keeps no data. "
     "Free models never see your screen."),
    ("What stays here",
     "Your keys and passwords, your files, and the engine's log of each task (on this computer only, kept 7 days, "
     "never typed text or pictures)."),
)

MODES = (
    ("Dry run (default)", "Plans on your real screen and shows the plan. Clicks and types nothing."),
    ("Background", "Acts in the app in front through Accessibility. Your pointer never moves."),
    ("Drive", "Uses the real mouse and keyboard: clicks (double and right clicks too), drags, scrolls and keys."),
    ("Guide", "Shows you each step on your screen (it points and draws) and says it. You do it; it clicks nothing."),
)
MODE_IDS = ("dry_run", "background", "drive", "guide")

STOP_LINE = ("Press Esc twice to stop everything. Moving the mouse or typing also stops it. It sends a "
             "message without asking again only when you named the person and the words; it always asks before deleting, paying or "
             "submitting, and never types a password, card number or code.")


LIVE_ITEM = ("Your voice, while Live talk is on",
             "From when you start a live talk until it ends, your voice streams to Oculiz AI, which passes it to "
             "Google's live voice model to talk back. It never sees your screen. Nothing is recorded or kept by Oculiz.")


OWN_KEYS_ITEM = ("Where it goes, with your own keys",
                 "You turned on your own AI keys: your request, the screen's text and pictures go to the AI you "
                 "connected (its own rules on keeping data apply), or to Oculiz AI when none is connected.")


def private_item() -> tuple:
    from . import private

    s = private.shared()
    return ("Private mode is on",
            f"The engine reads and works only in {s['name'] if s else 'the app you shared'}. In every picture of the "
            "screen, everything else is blacked out before it leaves this computer. (The old companion, if you turn it "
            "on, still reads the names of buttons in the app in front.)")


def as_dict() -> dict:
    from ... import edition
    from . import live, private

    items = ITEMS + ((OWN_KEYS_ITEM,) if edition.own_keys() else ()) + ((LIVE_ITEM,) if live.enabled() else ()) \
        + ((private_item(),) if private.on() else ())
    return {"title": TITLE, "items": [{"title": t, "text": x} for t, x in items],
            "modes": [{"title": t, "text": x, "id": i} for (t, x), i in zip(MODES, MODE_IDS)], "stop": STOP_LINE}
