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
    ("Drive", "Uses the real mouse and keyboard."),
)

STOP_LINE = ("Press Esc twice to stop everything. Moving the mouse or typing also stops it. It always asks before "
             "sending, deleting, paying or submitting, and never types a password, card number or code.")


LIVE_ITEM = ("Your voice, while Live talk is on",
             "From when you start a live talk until it ends, your voice streams to Oculiz AI, which passes it to "
             "Google's live voice model to talk back. It never sees your screen. Nothing is recorded or kept by Oculiz.")


def as_dict() -> dict:
    from . import live

    items = ITEMS + ((LIVE_ITEM,) if live.enabled() else ())
    return {"title": TITLE, "items": [{"title": t, "text": x} for t, x in items],
            "modes": [{"title": t, "text": x} for t, x in MODES], "stop": STOP_LINE}
