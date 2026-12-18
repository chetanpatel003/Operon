# Mac handover: branch `engine/freefall-parity` (PR 97)

Written 18 December 2026. Everything from the Windows side is on this branch, and it already contains all of `main`.

**What has been tested:** the app was driven live on Windows on 18 December, build `09d28bb`: web answers, Spotify and
YouTube controls, Netflix (profile, search, play, pause), opening apps, pointing, and making an Excel file worked. The
bugs that run found are fixed in the commits after it, covered by `tests/test_live_18dec.py`; a live check of those
fixes on Windows comes next. **Nothing on this branch has been run on a Mac**: not the build, not the Rust shell, not
the AppleScript. Expect fixes to follow on this same branch, so pull again before a release build.

## Build it

```bash
git fetch origin
git switch engine/freefall-parity
git pull
./build_mac.sh            # SKIP_DMG=1 ./build_mac.sh for the .app only
```

The `.dmg` lands in `Oculiz_MacOS/dist/`. No new Python packages: `requirements.lock` is the same as on `main`. The
script now also drops Google's unused service descriptions, as the Windows build does (about 108 MB there). Run
`scripts/make_dev_cert.sh` once, or macOS asks for its permissions again after every build.

Needed permissions: Accessibility, Screen Recording, Microphone, and Automation for System Events, Spotify, Music,
QuickTime, VLC, Word, Excel and PowerPoint as each is first used.

## What is new

- **Engine:** a typed or spoken request is worked until it is done, checked on the screen, with one approval per task.
- **Direct lane** (`engine/direct.py`): settings, facts, windows, media and apps by plain words, with no AI call.
- **Background work:** settings, players and Spotify change without taking the mouse; on Windows, open Office files too.
- **Settings pages** (`platform/settings_pages.py`): opened only when asked for, then walked by clicks.
- **Look and feel:** `frontend/premium.css`, `motion.css`, `motion.js`, `settings-ui.js`, `sounds.js`. Shared pages, so
  the Mac gets them as they are. The ring by the cursor is gone; the voice level now sits in a pill beside the orb.

- **Live questions** (the next match, trains, weather, news, fares) go straight to the web search and are answered in the
  card, with no look at the screen. Lists, quotes and long text in an answer are safe.
- **Keyboard:** copy, cut, paste, undo, redo, Backspace, Delete, bold, italic, underline, select all, and selecting by
  letter, word, line or to the end. The AI may use Windows' or the Mac's names (`autopilot/keys.canonical`). Delete asks
  first outside a text box or an editor. New Mac code to check in `companion_mac.rs`: `forwarddelete` (key 117), and
  `shift+home`, `cmd+home` and the like turned into cmd with an arrow.
- **Mouse:** left, right and middle click, double and triple, with shift, ctrl, alt or cmd held, drag (also over words to
  select them), hover, and scrolling four ways. Nothing new in Rust; only the AI's instructions changed.
- **Typing** several lines at once, **select all** (`cmd+a`), full screen for the video that plays, and the user's own
  folders opened at once. Rust changed too: `KEY_COMBOS` in `shell_socket.rs`.

- **Questions about the open file** ("summarise the pdf", `engine/open_doc.py`): the file in front is read whole from the
  disk, with no picture. The Mac finds it by `browser_page`'s file:// address or by the name in the window's title; Preview's
  title has the name, so it should work there too, but that is unchecked.
- **The answer card** shows lists as bullets or numbered steps, and scrolls when an answer is long.
- **No more silent waits:** a reply the app can't read is asked for again at once, and a task that only told or showed
  something ends there.
- **Server:** Haiku answers every route first (Gemini only when Haiku fails). The engine's calls think lightly and keep
  their instructions cached: deployed, nothing to do.

## Please decide or know

1. **Messages.** "Send a hi to Chetan on WhatsApp" is sent without a second "Send?" card, when code can prove on the
   screen that it is the person and the words the user named (`engine/asked_send.py`). Anything else still asks. This
   loosens the earlier "always ask before sending" rule; it was Shahbaz's decision on 18 December.
2. **Contract files.** `autopilot/types.py` and the drivers were changed, with Shahbaz's approval.
3. **The worker is deployed from this branch** (18 December, `wrangler deploy --var EVAL_DAILY_CAP:1500`). Deploying from
   `main` would undo this:
   - **Haiku first for everything** (`AI_MODELS_FIRST`): Claude Haiku 5.5 through OpenRouter with zero data retention,
     then Gemini Flash-Lite, then each route's old list. A model the user picks in the app still goes first.
     `AI_MODELS_FIRST = ""` puts the old order back.
   - **Web search is on** (`GLOBAL_DAILY_SEARCH_ASKS`, 300 a day for testing; choose the real cap before release).
   - `wrangler.toml` now has the live values of `OPENROUTER_FOR_USERS` (1) and `GLOBAL_DAILY_PLAY_SEARCH_ASKS` (50).
     `EVAL_DAILY_CAP` is still "" in the file and 1500 live, so pass it with `--var` as above.
   - **The founders' accounts have higher limits** (`TEAM_DAILY_LIMIT` 3,000 a day, `TEAM_ACCOUNT_IDS`); everyone else keeps
     400 engine calls a day and their plan's credits.
   - Cloudflare's free plan takes 64 variables and secrets together, and we are at 64. A value that is the code's own
     default stays a comment in `wrangler.toml`.
   - **OpenRouter has credit since 18 December**, and Haiku and web search were both checked live after that. If searches
     start to say "isn't available" and Gemini answers everything, look at the OpenRouter balance first: an empty account
     answers 402, and the worker logs the reason.
   - The stronger planner (`AI_MODELS_ENGINE_HARD_CHAIN`) is ready but off, until its cost is approved.
4. **Voice replies** are off by default (Settings, Companion).

## What the Mac has, and what it lacks

| Feature | Mac code | State |
|---|---|---|
| Click, drag, scroll, keys | `src-tauri/src/companion_mac.rs` (`pointer`) | Written, never compiled on a Mac |
| Dark mode, volume, mute, Wi-Fi, Bluetooth, brightness, Night Shift, keep awake, lock, wallpaper | `recipes.MacRunner` | Written; see `mac-manual-checks.md` for the older ones |
| **Displays: only this screen, duplicate, extend** | none | **Missing.** Add `display` to `MacRunner.read` and `write` (CoreGraphics `CGConfigureDisplayMirrorOfDisplay`) |
| Snap, maximise, minimise, other screen | `arrange._mac_arrange` | Written. It always moves **window 1** of the app, not the window the user named |
| Settings pages | `settings_pages.PAGES[].mac` | Addresses filled in, unchecked. No Mac page for Control Panel, Start menu or installed apps. The window is not brought forward as on Windows |
| Player controls | `media.mac_sessions` | AppleScript per player, so only the players in `_MAC_PLAYERS`; a browser tab is not covered |
| Full screen for a browser's video | `direct._full_screen` | Needs the browser's player, which `mac_sessions` doesn't list: on a Mac it maximises the window instead |
| Spotify by its own tool | `spotify.py` | Looks for `spotify_cli` inside `Spotify.app`; whether the Mac app ships it there is unknown |
| A song puts the user's screen back | `engine/loop.py screen_home` | Windows only; returns None on a Mac |
| New Excel and Word files | `office_mac.py` | Written before this branch, unchecked |
| **Editing the open PowerPoint, Excel or Word file in the background** | none | **Missing.** `office_live.available()` is False, so the AI is never offered it and uses the screen instead. The place to add it is `_Doc` (root, kind_name, constant) |
| RAM, CPU, drives, battery, uptime, network | `platform/system.py` | Shared code through psutil |
| Wake word, sounds, voice pill | shared | Unchecked on a Mac |

## First checks on a Mac

1. It builds, opens, and the orb shows. Click it: the voice pill slides out and moves with your voice.
2. "Turn on dark mode", then "undo that". "Set volume to 30". "How much RAM is being used".
3. "Open display settings": System Settings opens on Displays and comes to the front.
4. "Snap Safari left", then with two Safari windows open.
5. Play something in Spotify, then "pause", "next song", "go forward 30 seconds". The mouse must not move.
6. "Open Notes and write a shopping list": the green pointer glides to each place and the screen edges glow.
7. "When is the next India match?" and "trains from Delhi to Patna tomorrow": a card with the answer, nothing opened.
8. "Open Notes and write a to-do list for a client meeting", then "select all the text and copy it".
9. In Notes: "select all", "copy", "paste", "undo", "redo", "press delete", "make it bold". Then in Finder: right-click a
   file, double-click a folder, and "press delete" with a file selected (a card must ask).
10. The AI works from what it sees: in an app whose accessibility tree is poor (a canvas, a game, an editor of its own),
    "write hello in it" must click the place in the picture and type there (`click_at`, then `type "text"` with no @N).
    On a writing page (`AXTextArea`, 200 points or taller: `page` in `ax.py`) typing adds at the cursor and never
    replaces what is there. Please check this one in TextEdit and Notes with text already in the note.
11. `python -m pytest -q` in `.venv-mac`.

## Known test failures (also on `main`)

On Windows, these fail without this branch too: `test_engine_e3_routines` (close name), `test_engine_e5_mcp` (stdio round
trip), `test_engine_t1` (trace), `test_engine_t4_ui` (doctor from the command line), `test_debug_trace` (2),
`test_login_note`, `test_part_c_intent` (short system prompt), `test_web_driver` (2).

## Round of 19 December, second part (found by using the installed app)

- `engine/surface.py`: whatever Oculiz opens (a folder, a file, a video) comes to the front. It needs `windows().stack` with titles and
  `show_window()` from the platform layer: please check both on a Mac.
- `platform/media.sees_video()`: Windows can say whether a browser video is playing, so a video that doesn't start is noticed and
  another one is opened. It returns False on macOS, where the old behaviour stays.
- `folders.where_kept()`: Windows may keep the Desktop in OneDrive. On macOS it returns the path unchanged.
- `asked_send.sends_unseen()`: words the AI wrote itself may be typed, but pressing Enter or Send on them always asks first. Both systems.
- Nothing in this round has been run on a Mac.
