# Manual debugging session, 7 December 2026

Prompts tried on the installed macOS build, what was expected, what happened,
and the proposed fix. Nothing here is implemented yet.

## D1. "open spider man trailer on youtube"

- **Expected:** opens `https://www.youtube.com/results?search_query=spider+man+trailer`
  at once (no model, no screenshot), says "Opening YouTube."
- **Got:** Look turn (gemini-flash-lite, 2.4 s), told the user to open Chrome;
  nothing opened. Trace: `path look`, `scope.actions []`.
- **Cause:** `sites.open_command` only matches a bare known site ("open
  youtube") or a bare domain. "open X on youtube" falls through; the words
  match `intent._SCREEN`'s command pattern ("open …"), so the turn captures and
  goes to Look, which is read-only (no `open_url`, `LOOK_HINT`).
- **Fix (`backend/companion/sites.py`):**
  - A search URL per known site that has one: YouTube
    (`/results?search_query=`), Google (`/search?q=`), Amazon (`/s?k=`),
    Wikipedia (`/w/index.php?search=`), Reddit (`/search/?q=`), GitHub
    (`/search?q=`), Netflix (`/search?q=`), Spotify (`/search/`).
  - `open_command` also matches "open/play/search/find/watch/look up X on
    <site>", "search <site> for X", "X on <site>" after an open verb; aliases
    apply ("on you tube").
  - Says "Opening YouTube." The gate's existing rule (query > 100 chars asks)
    still covers long queries.
  - A site with no search URL, or "open my invoice on drive", falls through as
    today.
- **Tests (red first):** the YouTube phrasing, an alias, a site with no
  search URL, a non-site target; router rule `open_site` picks them.
- **Side note:** that turn's `capture_rule` was `follow_up`, though
  `words:needs_screen` comes first in `router_rules.CAPTURE`; a later turn
  recorded `words:needs_screen`. Check whether the installed build matches
  source.

## D2. "open report file on desktop"

- **Expected:** find the file named like "report" on the Desktop and open it
  in its default app (one match), or ask "Which one?" listing the matches
  (several), or say none was found. No screenshot needed.
- **Got:** "Thinking it through" for ~20 s, then a Look turn: two spoken
  lines and a ring near the bottom-left (x 20, y 790: the Dock); nothing
  opened. Trace (21:33:36): `path look`, `capture_rule words:needs_screen`,
  gemini-flash-lite, `first_token_ms 19707`, `latency_ms 20298`; the model
  also sent `plan` and `step`, both `dropped:guiding`.
- **Causes:**
  1. No route can open a file. Files (`profiles.FILES`) has no open
     operation and `intent.files_request` doesn't match "open … file"; Look
     can't act; Query's `open_url` is for URLs only.
  2. First token took 19.7 s against the 20 s screen timeout
     (`brain.SCREEN_FIRST_TOKEN_TIMEOUT_S`): one more second and it would
     have timed out and put the model aside. The previous two Look turns took
     2.3 s, so this is variance on the Gemini side, worth watching in the
     trace across turns.
  3. Look's model tried to start a walkthrough (`plan`, `step`) despite
     `LOOK_HINT`; the commands were dropped, but the reply was built around a
     plan the user never saw.
- **Fix:**
  1. Route "open <name> (file|document|pdf|…) (on|in|from) <folder>" to Files
     (`intent.files_request`, `router_rules.FILES`), no capture.
  2. Add a read-only `open_file` operation (`platform/files.py`: `open` on
     macOS, `os.startfile` on Windows), only inside an approved folder (folder
     card as today), never-touch list applies; tier read_only (opening
     doesn't change the file). Files searches the folder by name: one match
     opens it ("Opening report.pdf."), several ask which one (names on the
     card, never in the trace), none says so.
  3. Not an app launch: executables, scripts, `.app`, `.command`, `.terminal`,
     `.workflow` are refused (or always ask, irreversible), since opening
     them runs code.
  4. Look: when the model sends `plan`/`step`, keep dropping them but record
     it as a count in the trace so the eval can catch prompt drift.
- **Tests (red first):** routing of the phrasing to Files; open_file inside
  and outside the approved folder; a symlink out; an executable refused;
  one/several/no matches; trace holds counts only.

## D3. "open whatsapp ans message shahbaz hi"

- **Expected:** Guide (premium model, screenshot), `rule words:wants_send`: a
  walkthrough. Step 1 opens WhatsApp (the app if installed, else WhatsApp
  Web), then find Shahbaz's chat, type "hi"; pressing Send is the user's
  (irreversible: the gate always asks before Oculiz sends anything).
- **Got:** Look (gemini-flash-lite, 2.0 s): "Press Command and Space to open
  Spotlight. That brings up the search bar to find any app." and a 6×6 ring
  at the screen's centre (640, 400). No step 2: the turn ended. Trace
  (21:37:12): `capture_rule words:needs_screen`, `rule screen_question`;
  `plan`, `step 1/3`, `wait_for_user` all `dropped:guiding`.
- **Causes:**
  1. `intent._SEND` is anchored at the start of the request: "message
     shahbaz hi" matches, but "open whatsapp and message shahbaz hi" doesn't.
     It also misses "text shahbaz hi" and "send shahbaz hi on whatsapp". So no
     Guide rule fires and the turn goes to Look.
  2. Look's model wrote a 3-step walkthrough anyway (third time today, see
     D2). Its plan, step and wait were dropped, so the user got step 1 alone,
     with nothing after it and no "Want me to walk you through it?".
  3. The ring has nothing to point at (a keyboard shortcut), so it drew a
     dot in the middle of the screen.
- **Fix:**
  1. `_SEND`: also match after a leading clause joined by and/then ("open X
     and message Y", "go to whatsapp then text Y"), and the verbs "text",
     "send <name> <words>", "ping", "dm", "whatsapp <name>". Keep "message"
     as a noun out ("this message", "the message says").
  2. When Look's model sends `plan`/`step`/`wait_for_user`, the request
     needed a walkthrough: re-route the turn to Guide (as stage2 does for
     need_screen) instead of dropping the commands, or at least end with
     "Want me to walk you through it?" and set `pending_guide` so a "yes"
     starts it. Trace the re-route (`router.stage2: look_guided`).
  3. Drop a ring whose box is smaller than ~12 px or that isn't on a control
     from the snapshot (a keyboard shortcut has no target); trace it as
     `dropped:no_target`.
- **Tests (red first):** `wants_send` on the compound phrasing, "text X hi",
  and the noun cases that must stay False; router picks Guide for them; a
  Look reply with plan/step re-routes (replay test); a tiny or off-control
  ring is dropped.
