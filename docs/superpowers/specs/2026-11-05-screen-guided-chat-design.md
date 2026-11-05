# Screen-guided chat — design

Date: 2026-11-05 · Status: draft for approval · Repo: Operon (product name Oculiz)

## 1. Intent

The core idea of Oculiz is a companion that can **see what the user sees and
guide them through any task**. Today, getting AI help with something on screen
means: take a screenshot → switch to a chat app → paste → type a question →
switch back. Oculiz removes that loop.

The user turns on screen sharing once and keeps working in their own app.
Oculiz sits beside it as a small always-on-top chat. Every message they send
while sharing is on automatically carries a fresh screenshot of what's in front
of them, so the answer can say "click the green **Insert** tab at the top left"
instead of generic instructions. No screenshotting, no pasting, no tab switching.

Version 1 is **chat (typed) guidance only**. Voice guidance is the preferred
mode long-term (if a voice session is open, guidance is spoken; otherwise it's
chat), but it's a later phase.

## 2. Goals (v1)

1. A **Guide mode**: one toggle turns screen sharing on; Oculiz shrinks to the
   existing floating widget beside the user's work, with a typed composer.
2. **Screenshot on send, and only on send.** Each message sent while Guide mode
   is on captures the current screen at that moment and attaches it.
3. **Guidance-shaped answers**: short numbered steps grounded in what's
   visible; for long tasks, give the next step or two rather than a wall of
   steps.
4. **Progress checks on request**: "done, what next?" / "is this right?" /
   "I'm stuck" each get a fresh screenshot; the conversation text carries
   which steps were already given, so the model knows where the user is.
5. Routes only to **vision-capable models**, defaulting to a free OpenRouter
   vision model so it costs nothing to use.
6. A **clear, always-visible indicator** that sharing is on, and a one-click
   stop.

## 3. Non-goals (v1)

- Voice guidance (spoken steps). Later phase.
- Oculiz acting on the screen (clicking, typing, mouse control). It **tells**,
  it never does.
- Background / continuous watching or automatic step detection. Explicitly
  rejected as too heavy for now.
- Drawing arrows or highlight boxes over the user's real screen.
- A browser (web page) version. Desktop app only (decided: the desktop app can
  hide its own window from captures, pick the right monitor, ask for
  permission once, and later run voice + global hotkey).
- Changing the existing voice live mode's behaviour beyond how it's entered.

## 4. Anti-goals (would be a failure even if it "works")

- Capturing anything when the user didn't send a message.
- Screenshots persisted to disk or chat history without the user choosing to.
- Oculiz's own widget covering the thing the user is asking about in the
  screenshot.
- Answers that say "I clicked…" or imply Oculiz did something on screen.
- Silently answering without the screen (e.g. permission off, no vision model)
  — the user must be told.

## 5. What already exists (build on it)

| Piece | Where | Reuse for v1 |
|---|---|---|
| One-shot screen capture + macOS Screen Recording preflight | `backend/screen.py` (`capture_screenshot_b64`, `capture_permitted`, `PERMISSION_HELP`) | The capture primitive. Needs a monitor choice (see §6.3). |
| Live session: background keyframe loop (~1.1 s) + `capture_now()` + active-window label | `backend/live.py` | **Do not start the background loop in Guide mode.** Reuse `_active_window_title()` for the image label. |
| `/api/query` streaming pipeline, accepting `attached_images_b64` + `image_labels`, vision fallback/captioning, quota fallback | `backend/main.py` (`query`, `_compose_prompt`, `_caption_screen_for_fallback`) | The request path for Guide-mode messages. |
| Floating widget mode (shrink to bottom-right, always on top), overlay bar, widget composer (`#widgetInput`/`#widgetSend`), tool/model selectors | `frontend/app.js` (`startLiveShare`, `exitFloat`, `renderReviewWidget`, `sendFromReview`), `frontend/overlay.*`, `src-tauri/src/main.rs` (`set_float_mode`, `set_overlay_visible`, `resize_widget`) | The UI shell. Today the widget composer only works after sharing stops and reuses the last screenshot; v1 makes it the primary input while sharing. |
| Conversation persistence | `backend/conversations.py`, `persistConversation()` in `app.js` | Keep text; store a "📷 screen attached" marker instead of image data. |

## 6. How it works

### 6.1 User flow

1. User clicks the screen-share button (or hotkey — builder's call whether the
   quick panel also gets it in v1; main window button is required).
2. If macOS Screen Recording permission is off → show `PERMISSION_HELP` in chat,
   stay in the normal window (existing behaviour, keep it).
3. Otherwise: window shrinks to the floating widget in its **Guide** layout —
   message thread + composer visible while sharing (not only after stopping).
   Overlay bar shows "Oculiz sees your screen when you send a message · Stop".
4. User types and sends. Widget shows the message with a small "📷 screen"
   chip; Oculiz captures the screen (§6.3), sends text + screenshot through
   `/api/query`, streams the answer into the widget thread.
5. User follows the step in their app, then sends "done" / "next" / "is this
   right?" → same path, fresh screenshot.
6. Stop sharing (widget or overlay button) → capture ability ends immediately;
   widget can expand to the main window with the full thread.

### 6.2 Request path

Frontend, on send while Guide mode is on:

1. Call a new backend endpoint `POST /api/screen/capture` → `{ ok, image_b64,
   label }` or `{ ok: false, error }`.
2. Send `/api/query` with the message, `history` (text only), and
   `attached_images_b64: [image_b64]`, `image_labels: ["now: <label>"]`,
   plus a new flag `guide_mode: true`.
3. If capture failed → still send the message without an image, and show a
   visible notice in the thread ("Couldn't see your screen — answering from
   your message only").

Keeping capture as its own call (rather than inside `/api/query`) lets the
frontend hide/exclude the widget around the exact moment of capture (§6.3) and
show the screenshot chip before the answer streams.

Only the **current** screenshot is sent per message. Earlier screenshots are
never re-sent; the text history is enough context for "what step are we on".

### 6.3 Capture details

- **Exclude Oculiz's own windows.** Preferred: mark the widget and overlay
  windows as excluded from screen capture (Tauri `set_content_protected(true)`
  → macOS `NSWindowSharingNone`, Windows `WDA_EXCLUDEFROMCAPTURE`). Builder
  must verify on current macOS that `screencapture`/`ImageGrab` actually
  honours it (newer macOS versions have been reported to ignore
  `NSWindowSharingNone` for some capture paths). Fallback if it doesn't:
  a Tauri command that hides widget + overlay, waits ~120 ms, the frontend
  captures, then a command restores them. The fallback flicker is acceptable.
- **Which screen**: the display the mouse cursor is on *(my call — a user
  guiding themselves is pointing at their work)*. Today `ImageGrab.grab()`
  grabs only the primary display; builder picks the per-OS method.
- Size/quality: reuse existing (`1568` long edge, JPEG q82).
- Label: frontmost app/window title via `live._active_window_title()`.

### 6.4 Guidance prompt

When `guide_mode` is true, `_compose_prompt` (or a system message) adds
guidance instructions, roughly:

- You're guiding the user through a task on their own computer. You can see a
  screenshot of their screen taken when they sent this message. You cannot
  click or type; the user does every action.
- Refer to things by what's visible: label text, colour, position ("the
  **Insert** tab, top-left").
- For multi-step tasks, give the next 1–3 steps, numbered, then stop and let
  the user do them. Don't dump 12 steps at once.
- When the user says done / next / is this right, compare the screenshot with
  the steps you gave: confirm, give the next step, or say what looks wrong and
  how to recover.
- If what's needed isn't visible (wrong app, scrolled away, a dialog covering
  it), say so and tell them what to bring on screen.

Exact wording is the builder's call; tune with real screenshots.

### 6.5 Routing

- Guide-mode messages always carry an image, so the existing "needs a vision
  model" routing applies. Default to a **free OpenRouter vision model** when
  OpenRouter is connected *(my call)*; manual tool/model override in the widget
  still works.
- If no vision-capable tool is connected → existing captioning fallback
  applies only if *some* vision tool exists; otherwise show a clear notice
  with how to connect one (OpenRouter free / Gemini free / Ollama vision).

### 6.6 Privacy and storage

- No capture happens except in direct response to a send in Guide mode. No
  background thread runs in Guide mode (do **not** call
  `live_engine.session.start()`).
- Screenshots live in memory for the request only; sent only to the model that
  answers (and the captioning fallback model, if used — existing behaviour).
- Conversation history saved to disk stores the text plus a `screen_attached:
  true` marker, not the image *(my call)*. The in-session widget may show a
  thumbnail of the last shot while the app is open.
- Routing log (`routing_log.jsonl`) records that an image was attached, never
  the image.

## 7. Open decision for Chetan

**What the screen-share button starts by default.** Today it starts the voice
live loop. v1 proposal: the button starts **Guide mode (chat)**, and the widget
gets a mic button that switches into the existing voice live loop. This
matches "voice when voice chat is open, chat otherwise", but changes current
behaviour for anyone used to the button starting voice.

## 8. Testing

- **pytest**: `/api/screen/capture` (permission-off path returns `ok: false`
  with `PERMISSION_HELP`; success path returns base64 + label; capture failure
  handled); `_compose_prompt` adds guidance instructions only when
  `guide_mode`; Guide-mode requests never start the live background loop;
  conversation save drops image data and keeps the marker.
- **Manual, macOS (primary dev machine) + Windows**: widget is absent from the
  captured image; capture follows the cursor's monitor; permission-off flow;
  a real 3–4 step task (e.g. Excel/Numbers pivot table, a System Settings
  change) guided end-to-end with "done / next" checks using a free vision
  model; stop sharing ends capture immediately.

## 9. Left to the builder

- Endpoint/flag names, widget layout details, prompt wording.
- Per-OS monitor-under-cursor capture method.
- Content-protection vs hide/show fallback, after verifying on real macOS and
  Windows.
- Whether the hotkey quick panel also gets Guide mode in v1 (nice-to-have).

## 10. Later phases (not this design)

1. Voice guidance: same flow, spoken steps, reusing the existing voice loop.
2. Optional auto-check: notice screen changes and advance steps (reusing
   `live.py` change detection), off by default.
3. On-screen pointers (highlight the element to click).
4. Acting on the screen, with explicit confirmation per action.
