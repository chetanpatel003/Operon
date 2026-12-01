# Oculiz Companion — design notes

The companion is Oculiz living next to your cursor: hold a key and talk, and it
looks at the screen you're on, answers out loud, and draws on the exact things
it's talking about. Ask "how do I…" and it guides you one click at a time. It
also dictates into any app, takes typed questions, and hands longer work to
background jobs.

## Using it (Windows)

| Keys | What happens |
|---|---|
| Hold **Ctrl+O**, talk, release | Ask about your screen. Oculiz answers out loud and points. |
| Tap **Ctrl+O** | Quick panel (as before). |
| Double-tap **Ctrl** | Type a question next to the cursor instead. |
| Hold **Ctrl+Win**, talk, release | Dictation: your words are typed into the app you're in. |
| **Esc** | Stop talking, clear the drawings, end a walkthrough. |

The talk key is configurable (Settings → Shortcuts). While Oculiz runs, the
talk key is not passed on to other apps (so Ctrl+O won't open files in Word or
a browser) — pick another binding if you rely on that shortcut.

## What we learned studying HeyClicky (the reference product)

Studied from its install folder, its own logs and the files it keeps for the
user — architecture only; no code, prompts or assets were copied.

- **Native shell**: .NET / WinUI 3 app. Full-screen transparent overlay windows
  drawn with Direct2D/DirectComposition; a low-level keyboard hook for
  modifier-only chords; Desktop Duplication for capture, prewarmed on key-down.
- **One model call per turn**: on key-up it sends the transcript, a ~1280×720
  screenshot of the display under the cursor, the page text (via its browser
  extension) and app context to a single "brain" model.
- **Answers are a script, not text**: the model streams short spoken lines
  interleaved with drawing commands in screenshot coordinates (ring, frame,
  point, arrow, numbered steps, cards, a click-to-continue target). Each line
  is sent to a realtime TTS voice; the marks after a line are released while
  that line is heard. Follow-up suggestion pills come at the end.
- **Walkthroughs**: a target waits for the user's click inside it; after the
  click a new screenshot is taken and the next step is asked for.
- **Drawings clear themselves** when the screen changes (click, app switch,
  scroll).
- **Background agents** run in a separate harness with a shell, web search and
  app connectors, each in its own folder with `output/`, `tmp/`, `report.md`.
- **Robustness tricks worth copying**: re-installing the keyboard hook when
  Windows silently drops it; stepping its own windows out of screenshots.

## How Oculiz does it

```
Rust shell (src-tauri/src/companion.rs)          Python backend (backend/companion/, backend/agents/)
  one overlay window per display  ──events──▶  companion.html/js  ──HTTP/SSE──▶  routes.py
  keyboard + mouse low-level hooks                                                 session.py  (one turn)
  cursor tracker @60 Hz, hit regions                                               capture.py  (screenshot)
  paste_text (clipboard + Ctrl+V)                                                  uia.py      (real control boxes)
                                                                                   brain.py    (model choice + stream)
                                                                                   script.py   (answer protocol parser)
                                                                                   speech.py   (voice, line timing)
                                                                                   recorder.py (hold-to-talk mic)
```

**Overlay windows** are transparent, topmost, never activated
(`WS_EX_NOACTIVATE`), hidden from Alt+Tab (`WS_EX_TOOLWINDOW`), click-through
(`WS_EX_TRANSPARENT`) except while the cursor is over one of the page's own
controls (the page registers those rects; the shell flips click-through per
display), and excluded from screen capture (`WDA_EXCLUDEFROMCAPTURE`) so the
model never sees Oculiz's own drawings. After creation no tao/Tauri window
setter is ever called on them: tao recomputes a window's styles from its own
flags on every setter and would drop these bits.

**A turn**: key down → mic opens and the user's window is remembered. Key up
→ transcript (local faster-whisper) while the display under the cursor is
captured (scaled so its long edge is 1280 px) and the foreground window's
controls are read through Windows UI Automation (name, kind, exact box) → the
model gets the screenshot, the control list in screenshot coordinates, the
cursor position, the active app and recent turns → it streams the protocol in
`script.py` → each `say` is spoken (OpenAI voice if connected, else the
Windows voice) and its marks are drawn as it starts → follow-ups.

**Answer protocol** (parsed with `ast`, never executed — unknown or non-literal
calls are dropped; stray prose is spoken):
`say`, `ring`, `box`, `point`, `arrow`, `num`, `underline`, `note`, `card`,
`target`, `wait_for_user`, `step`, `next`, `done`, `copy`, `open_url`,
`handoff`, `title`.

**Pointing accuracy**: the model is given exact control boxes to copy. A
`ring`/`target` the model estimated is snapped onto the real control under its
centre (UIA `ElementFromPoint`, walked up to the nearest clickable ancestor)
when the two clearly agree; a box that already matches a listed control is
left alone.

**Walkthroughs**: a `target` keeps the answer on screen with a step bar; the
next click anywhere advances (the model judges from the new screenshot whether
it was the right click). `wait_for_user` shows a "Done, next" button. Scrolling
turns the step into a manual one (the target would be stale). Esc or Stop ends it.

**Model choice** (`brain.py`): a pinned `companion_model` setting wins;
otherwise Oculiz Pro, then OpenRouter (a fast vision model good at UI
grounding, checked against the live catalogue), then a direct key.

**Background jobs** (`backend/agents/`): an OpenAI-compatible tool loop
(OpenRouter or OpenAI key) with `update_plan`, `run_command` (PowerShell in the
job folder), `write_file` (job folder only), `read_file`, `list_dir`,
`web_search` (OpenRouter web plugin), `fetch_url`, `ask_user`, `finish`.
Commands that change or delete things outside the job folder, or touch system
settings, pause for the user's approval. Progress streams to the main window
(Jobs panel) and the overlay (toasts).

## Testing without a key or a real keyboard

- `OCULIZ_FAKE_BRAIN=1` (backend): a scripted model and agent that point at
  the first real control and make a file — exercises everything but the AI.
- `OCULIZ_COMPANION_TEST=1` (shell): accepts simulated key/mouse input and
  leaves the overlays visible to screen capture.
- `OCULIZ_EXTERNAL_BACKEND=1` (shell): use a backend you started from source
  on port 7842 instead of the bundled one.
- `companion.html?debug=1` in a browser: `__oc.play([...events])` replays a
  turn's events to check drawing and layout.

## Known limits

- Windows only for now (the macOS shell still has the quick panel only).
- If HeyClicky (or another app with a keyboard hook) is running, double-tap
  Ctrl and Ctrl+Win are shared with it and both apps react.
- The natural voice needs an OpenAI key; without one the Windows voice is used.
- Speech recognition is local Whisper "base" (English by default; Settings →
  Companion → Speech language).

## "Hey Oculiz", the floating orb and the cursor O (0.3.0)

**Wake word** (`backend/companion/wake.py`). While `wake_word_enabled` is on,
a thread keeps the default microphone open and cuts the audio into short
bursts with an adaptive energy detector. Only bursts (0.35–9 s) are run
through the local Whisper model, and only their first 2.6 s unless the wake
phrase is found. `match_wake()` accepts the spellings Whisper actually
produces ("Oculus", "O'Cullis", "O cool is", ...) after a greeting ("hey",
"okay", ...); without a greeting the name must be said on its own and match
closely, so "Oh, cool." or "Oculus makes headsets" never wake it. Nothing is
stored or sent anywhere. Low-confidence segments (`no_speech_prob > 0.6` or
`avg_logprob < -1.1`) are dropped, since Whisper invents words on noise.
The listener pauses while the hold-to-talk recorder is open or Oculiz is
speaking. When the mic can't be opened it retries, re-reading PortAudio's
device list (a Bluetooth headset that connects later otherwise shows up as
"Device unavailable"). On a match it publishes `{type: "wake", command, x, y}`
on `GET /api/companion/wake/stream`; the overlay on the display under the
cursor runs `command` directly ("Hey Oculiz, what's this error?") or starts
a hands-free listen that ends after ~1.1 s of quiet (7 s with no speech
cancels; 30 s maximum).

**Closed but still running.** Closing the main window hides it to the tray
(`run_in_background`, default on); the tray icon has Open / Quit. With
`start_at_login` (default on) the shell writes
`HKCU\...\Run\Oculiz = "<exe>" --background` on every launch (release builds
only), and `--background` starts with the main window hidden.

**Floating orb** (`#orb` in `companion.html`). It lives on one display, at
`orb_position = {display, fx, fy}` (fractions of that display), or at the
right edge of the primary display by default. Its rect is a hit region, so
it is clickable; while it is being dragged the whole display becomes a hit
region so a fast drag isn't lost. `orb_open_on`: `hover` opens the menu
(Talk / Type / Open Oculiz) when the cursor comes within 30 px and a click
on the orb talks; `click` toggles the menu. Esc or a click elsewhere closes it.

**Cursor O** (`companion_cursor_style`). The O by the pointer appears only
while Oculiz is working (listening, thinking, speaking or pointing); the rest
of the time the pointer is just the user's mouse. `animated` adds a slow
drift and orbiting motes while it points or talks; `static` keeps the plain O.
(Older saved values `off`, and the `companion_show_buddy` switch, read as `static`.)

**Click-through and hit regions.** An overlay is click-through only while it
has `WS_EX_LAYERED | WS_EX_TRANSPARENT`; over a hit region both are removed.
Removing only `WS_EX_TRANSPARENT` is not enough: a layered window that never
had `SetLayeredWindowAttributes` is skipped by hit-testing, so clicks fell
through to the app underneath (0.3.0 bug: the orb couldn't be clicked or dragged).
