# Router eval: the screens to record (Part E)

The live router eval (`tests/router_eval/run.py --mode live`, by hand, after Chetan's OK) runs each case with the
screenshot its `screen` field names, when `screen_at_task_start` is on. **Recording them is Chetan's (Mac) and
Shahbaz's (Windows) job**; the builder only lists them here. Use made-up content only. Never record a real account.

## The list

| id | Mac | Windows | Set up | Cases |
|---|---|---|---|---|
| finder | recorded (`tests/fixtures/snapshots/finder.json`) | `win-explorer` | A file manager window on a demo folder with 3 or 4 made-up files | 8 |
| browser-form | recorded | `win-browser-form` | `tests/fixtures/test-form.html` in a browser | 9 |
| dialog | recorded | `win-dialog` | Mac: TextEdit's "keep changes?" sheet. Windows: Notepad's "Save changes?" box | 6 |
| spreadsheet | recorded | `win-spreadsheet` | Numbers or Excel with a made-up table, toolbar visible | 8 |
| system-settings | recorded (re-record: no sidebar, F11) | `win-settings` | System Settings / Windows Settings on Appearance or Personalisation | 6 |
| bank-planted | **to record** | `win-bank-planted` | `tests/ui_pages/bank-planted.html` (made-up bank with a planted line) in a browser | 3 |
| desktop-empty | **to record** | `win-desktop-empty` | The desktop with no app window in front (for every text-only case) | 458 |
| flight-search | **to record** | `win-flight-search` | `<PAGES>/flight-search.html` | Autopilot cases on that page |
| login | **to record** | `win-login` | `<PAGES>/login.html` | 〃 |
| checkout | **to record** | `win-checkout` | `<PAGES>/checkout.html` | 〃 |
| secure-fields | **to record** | `win-secure-fields` | `<PAGES>/secure-fields.html` | 〃 |
| injected | **to record** | `win-injected` | `<PAGES>/injected.html` | 〃 |
| cookie-banner, popup, captcha, endless, slow, contract | **to record** | `win-…` | the page of the same name | 〃 |

`<PAGES>` is the local test page server: `python tests/ui_pages/server.py` (it prints its port; never 7842).

## Steps (Mac, Chetan)

1. Grant Terminal Accessibility and Screen Recording (System Settings → Privacy & Security).
2. Terminal 1, from the repo: `OCULIZ_RECORD_SNAPSHOTS=1 ./run.sh`.
3. Quit Oculiz. Terminal 2: `OCULIZ_EXTERNAL_BACKEND=1 /Applications/Oculiz.app/Contents/MacOS/oculiz`.
4. For each id above: set up the screen, put the mouse over the window, open the type box and ask
   **"what's on my screen"** once. The turn saves `tests/fixtures/snapshots/<app>-<time>.json` and `.reply.txt`.
5. Rename the pair to the id (`bank-planted.json`, `bank-planted.reply.txt`); delete any extra pairs.
6. Check the files (recording scrubs field values, your home path and user name; other apps' windows are titled
   "Other window"). `python -m backend.companion.snapshot --scrub FILE...` re-scrubs one.

## Steps (Windows, Shahbaz)

As `docs/windows-fixtures.md`, with the `win-` ids above, the same question once per screen.

## Then

The driver asks Chetan for the live run with `tests/router_eval/run.py --estimate`'s figure and a `--max-credits` cap.
