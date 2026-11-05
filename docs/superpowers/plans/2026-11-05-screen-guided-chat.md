# Screen-Guided Chat (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** While screen sharing is on, every typed message in the floating widget carries a fresh screenshot of the screen under the cursor, and the answer comes back as short, screen-grounded steps.

**Architecture:** A new capture endpoint returns one screenshot of the display under the mouse. The frontend hides Oculiz's own windows (new Tauri command) around that call, then sends the message through the existing `/api/query` pipeline with `guide_mode: true`, which adds guidance instructions and prefers a free OpenRouter vision model. No background capture thread runs in Guide mode.

**Tech Stack:** Python 3.12 / FastAPI / Pillow (backend), vanilla JS (frontend), Tauri 2 / Rust (shell), pytest.

**Spec:** `docs/superpowers/specs/2026-11-05-screen-guided-chat-design.md`

## Global Constraints

- Capture only in direct response to a send in Guide mode. Never call `live_engine.session.start()` from Guide mode.
- Screenshots: long edge 1568 px, JPEG quality 82 (existing `screen.py` values).
- Never persist image data to conversation files or the routing log; store `screen_attached: true` instead.
- Oculiz tells, never acts: the guidance prompt must state the user performs every action.
- Open decision resolved by default (Chetan didn't answer): the screen-share button starts Guide mode; a mic button in the Guide widget switches to the existing voice live loop.
- Window exclusion: use hide → capture → restore (works on every OS/version) instead of content protection, which would also hide Oculiz from Zoom/Meet shares while on.

## Review Focus

1. Screen Recording permission off on macOS → Guide mode must not start; the permission help appears in chat.
2. Capture fails mid-session (display asleep, locked) → message still sends, with a visible "couldn't see your screen" notice.
3. No vision-capable tool connected → clear notice naming how to connect one; not a silent text-only answer.
4. Cursor on a secondary monitor → that monitor is captured, not the primary.
5. Capture call throws while Oculiz windows are hidden → windows are always restored (`finally`).

---

### Task 1: Capture the display under the cursor

**Files:**
- Modify: `backend/screen.py`
- Test: `tests/test_screen_capture.py`

**Interfaces:**
- Produces: `screen.cursor_display_bbox() -> tuple[int,int,int,int] | None` and `screen.capture_for_guide() -> tuple[str | None, str]` (base64 JPEG, frontmost-app label).

- [ ] Tests: `test_capture_for_guide_uses_cursor_bbox` (monkeypatch `cursor_display_bbox` → `(1440,0,3360,1080)`; fake `ImageGrab.grab` records `bbox`; asserts bbox passed and result decodes as JPEG ≤1568 px); `test_capture_for_guide_falls_back_to_full_screen_when_bbox_unknown`; `test_capture_for_guide_returns_none_when_not_permitted`; `test_capture_for_guide_returns_none_when_grab_raises`.
- [ ] Implement: macOS via CoreGraphics (`CGEventGetLocation`, `CGGetActiveDisplayList`, `CGDisplayBounds`) → point-space bbox for `ImageGrab.grab(bbox=…)`; Windows via `GetCursorPos` + `MonitorFromPoint` + `GetMonitorInfoW` with `all_screens=True`; any failure → `None` (full-screen grab). Label from `live._active_window_title()`.
- [ ] Run `pytest tests/test_screen_capture.py -v` → PASS. Commit.

### Task 2: Guide-mode API (capture endpoint, request flag, prompt, routing, storage)

**Files:**
- Modify: `backend/models.py`, `backend/main.py`, `backend/router.py`
- Test: `tests/test_guide_mode.py`

**Interfaces:**
- Consumes: `screen.capture_for_guide()`.
- Produces: `GET /api/screen/status → {permitted: bool, help: str|None}`; `POST /api/screen/capture → {ok: true, image_b64, label} | {ok: false, error}`; `QueryRequest.guide_mode: bool = False`; `ConversationMessage.screen_attached: bool = False`; `main.GUIDE_INSTRUCTIONS: str`.

- [ ] Tests: capture endpoint ok/permission-off/failure; `_compose_prompt` includes `GUIDE_INSTRUCTIONS` only when `guide_mode`; guide routing picks `openrouter` + its vision model when connected and no override, keeps manual override; no live session started by a guide `/api/query`; conversation save keeps `screen_attached` and drops unknown image fields; routing log `context_types` includes `"screen"` when images attached.
- [ ] Implement. Guide instructions: user does every action; refer to visible labels/positions; next 1–3 numbered steps then stop; on done/next/is this right compare with steps given; say when the needed thing isn't visible; never claim to have clicked.
- [ ] Run full `pytest -q` → only the 4 pre-existing stripe failures. Commit.

### Task 3: Shell command to hide Oculiz around a capture

**Files:**
- Modify: `src-tauri/src/main.rs`, `src-tauri/build.rs`, `src-tauri/capabilities/default.json`

**Interfaces:**
- Produces: Tauri command `hide_for_capture(hidden: bool)` — hides `main` + `overlay` (only those visible), restores exactly those and refocuses `main`.

- [ ] Implement; register in `generate_handler!`, `build.rs` command list, `allow-hide-for-capture` in capabilities.
- [ ] Run `cargo check` in `src-tauri` → success. Commit.

### Task 4: Guide widget in the frontend

**Files:**
- Modify: `frontend/index.html`, `frontend/app.js`, `frontend/style.css`, `frontend/overlay.html`/`overlay.js` (text only)

**Interfaces:**
- Consumes: Tasks 2 and 3.

- [ ] Share button → `startGuide()`: check `/api/screen/status` (permission off → help in chat, stay in window); else float mode + overlay + tall widget in `guide-active` layout (thread + composer + "Sharing" badge + mic + stop).
- [ ] `sendGuideMessage(text)`: show user message with "screen attached" chip; `hide_for_capture(true)` → 150 ms → `POST /api/screen/capture` → `finally hide_for_capture(false)`; `/api/query` with `guide_mode: true`, image + `now: <label>`; stream into widget; notices on capture failure / `notice` events; persist with `screen_attached`.
- [ ] Mic button → stop Guide, start existing `startLiveShare()` voice loop. Stop → capture ends; widget shows the review layout.
- [ ] Manual check (see Task 5). Commit.

### Task 5: Verify end to end

- [ ] `pytest -q`; `cargo check`; `node --check frontend/app.js`.
- [ ] Run backend (`./run.sh`), exercise `/api/screen/status`, `/api/screen/capture` (confirm cursor-display image), and a guide `/api/query` against a free model if OpenRouter is connected.
- [ ] Desktop build + real multi-step task: Chetan to run on macOS (needs Screen Recording grant) and Windows.
