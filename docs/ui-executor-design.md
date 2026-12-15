# UI executor ("Autopilot"): design

Status: the contract (UIX-0, 9 December 2026). Every UIX session follows this
spec. Sessions, branches and file ownership: [ui-executor-sessions.md](ui-executor-sessions.md).
Test pages: [ui-executor-test-pages.md](ui-executor-test-pages.md).

## What it is

Autopilot does a task by itself on a website, and later in a desktop app, by
clicking and typing: "find flights from Delhi to Mumbai on the 20th", "fill in
this contact form with my details". It is a new profile (`autopilot`) on the
companion's shared loop, task system, trust gate and trace
([companion-architecture.md](companion-architecture.md)). It is not a second
agent system.

## Decisions

- **Web lane first, desktop lane last.** The web lane (UIX-B) drives a page;
  the desktop lane (UIX-D) drives an app through the platform layer, after the
  web lane works.
- **Oculiz's own browser window, never the user's Chrome.** It is visible by
  default, with an "Oculiz is driving" bar (Stop, Take over). The user can take
  over at any time and does sign-ins and CAPTCHAs themselves. Driving the
  user's own Chrome and a minimized mode are later work.
- **Form data comes from a saved profile** (name, email, phone, address),
  approved **once per task** on the plan card, which lists each field and its
  value. Oculiz never types a password, card number, ID number or one-time
  code.
- **Ships off.** The `autopilot_enabled` setting is off by default, and only a
  click in Settings turns it on. No words, model output, page or file can turn
  it on. Until UIX-A adds that click-only row, the key is not in
  `backend/settings.py`'s `_DEFAULTS`, so the generic settings save drops it.

## The loop: Observe, Decide, Check, Act, Verify

Only Decide calls a model. Everything else is code.

```
Observe ─▶ Decide (model, or a recipe) ─▶ Check (code) ─▶ Act (driver, via act()) ─▶ Verify (code)
   ▲                                          │ ask / never                             │
   └──────────────────────────────────────────┴─────────────────────────────────────────┘
```

### Observe

`Driver.observe()` returns an `Observation`: a numbered control list plus the
page's or app's text.

```
@12 textbox "From" value="Delhi"
@13 textbox "To" value=""
@14 button "Search"
@15 textbox "Password" secure
```

Each `Control` has its ref, role, name, state, value, box, fingerprint and a
secure flag. A hidden control is never listed. A secure field's value is never
read. The page or app text (`data_text`) goes to the model only inside a
fenced DATA section, never in the instructions. Nothing in it is ever followed
as an instruction; this is the same rule as Files' `source=file` text.

### Decide

One model call returns **one** command from this small language:

| Command | Meaning |
|---|---|
| `click @ref` | click a control |
| `type @ref "text"` | type into a field |
| `select @ref "option"` | choose an option |
| `key "Enter"` | press one key (`types.KEYS`) |
| `scroll up` / `scroll down` | scroll the page or window |
| `open url "…"` | open a page (web lane) |
| ~~`open app "…"`~~ | not offered (F268, 12 December 2026): opening an app is Files' job |
| `wait_for "…"` | wait until text or a control shows |
| `back` | go back one page |
| `say "…"` | tell the user something |
| `ask "question" ["a", "b"]` | ask the user, with choices |
| `done "summary"` | the task is finished |

The model never writes code or shell text. A translator (UIX-A) parses the
reply into a `Command`. An unknown command, a missing argument
(`types.REQUIRES`) or code in the reply is refused with a one-line reason
(`errors.LINES`) and logged in the trace. A recipe (below) can produce a
command with no model call.

**F268 (PR A, 12 December 2026).** Decide's list has no `open app` in any lane; if a model still sends it, or a driver
answers `not_supported`, the command goes back to the model **once** with a code line in its history ("That command
isn't available here: <kind>. Use another command."); a second one takes the usual hand-over (Guide). A website task
that starts on a blank window: when the user's words name a site (an address, a site in `sites.py`, a bare domain),
code opens it as step 0 with no model call (`loop.start_url`); otherwise Decide is told by code "No page is open:
start with open url for the site the task names, or ask."

### Check (code, never the model)

Each command gets a tier from the control's role and the action, plus the
task's scope. English labels are only an extra signal, never the main one
(the F19 rule, `gate.control_tier`).

| Tier | What | Examples |
|---|---|---|
| 1 Read | runs | observe, scroll, wait_for, back, open a page inside the scope |
| 2 Change | runs, with undo where there is one, logged in "What Oculiz did" | type into a field, choose an option, set a filter |
| 3 Ask first | a card worded by code, then runs on Confirm | send, submit, buy, pay, delete, sign-in, account changes; a new domain outside the request or the approved list; downloads and uploads; anything whose idea came from page or screen text (the card names the source) |
| 4 Never | handed to the user | password, card, ID number and one-time-code fields; security settings; permission prompts; CAPTCHAs |

A typed value must come from the user's request, an approved profile field or
a value the user confirmed (the F117 rule). Anything else is refused with
`value_not_allowed`. A `Verdict` carries the tier, whether the command may run
now, the reason code, the card text and the source (user, screen, page,
profile).

### Act

The command runs through a `Driver` (web lane or desktop lane), and through
`act()` and the trust gate like every other companion action. The driver is
mechanics only. It still refuses two things no check may allow: a ref that is
not on the screen (`no_such_control`) and typing into a secure field
(`secure_field`).

### Verify

Verify reuses F120's expected-change check (`Command.expect`, the kinds in
`types.EXPECTED_CHANGE_KINDS`). If nothing changed, it retries once a
different way (the escalation ways, `escalate.py`), then hands the step to
Guide (ringed, "I couldn't do this one…"). Sign-in, two-factor, CAPTCHA,
payment and unexpected dialogs go straight to the user (`errors.TO_USER`,
`sensitive.py`): they are never tried and never retried.

## Limits and control

- **Per task:** 40 steps, 5 minutes, 3 domains and 60 s per step
  (`types.TaskLimits`). A limit reached ends the task with a line written by
  code.
- **Stop:** Esc, the bar's Stop and "stop" always work
  (`Driver.stop_requested`).
- **Pause:** moving the mouse or typing in the window pauses Autopilot
  (`Driver.pause_requested`). It acts on nothing until the user lets go or
  resumes.
- **Plan card first** for a task over 3 steps or with a Tier 3 step. The card
  lists the steps and every profile field and value to be typed. Confirm
  approves them for this task only.
- **One task record** on the shared task system (`tasks.py`, `resolve.py`).

## The desktop lane as built (UIX-D, 10 December 2026)

`backend/companion/autopilot/desktop/` is a `Driver` on the platform layer. It
passes `tests/ui_driver_contract.py` on the five Mac recordings (2x) and on
the same recordings through `WinPlatform` (1x and 1.5x) until the `win-*`
fixtures are recorded. It ships off, like the rest of the executor.

- **Act** goes through `escalate.run_step`: the accessibility press or
  set_value, then the shell's click, then the keyboard; each through `act()`
  and the gate. `open app` starts programs only through `platform/proc.py`
  (F119).
- **Pause and stop** (`desktop/signals.py`): the cursor is polled every
  0.25 s with 6 points of jitter; the driver's own clicks and cursor moves
  never pause. Esc, the bar's Stop and close stop.
- **The bar** (`desktop/bar.py`, events of type `driving`: on, paused,
  handoff, off) is drawn by `frontend/driving-bar.js`, loaded by one script
  tag and one `case "driving"` line in `companion.js`. A step it can't do
  goes to Guide, ringed (`desktop/handoff.py`).
- **Not supported yet** (each says `not_supported`): `key` (act() has no key
  action, F218), scroll, select on a non-combobox and expand (F216). The shell
  sends only Space, Return and Tab (F215).
- **Sign-in rule.** The contract screen's secure field is named "Password",
  so `sensitive.classify` hands every click on that screen to the user. The
  desktop suite runs the contract on a copy whose secure field is named
  "Nickname" (still secure), and proves the hand-off on the unmodified screen.
  A later contract change could accept a hand-to-user outcome for click-Next.
- **Windows live checks 70-76** (`docs/ui-executor-windows-checks.md`) run
  in-process by hand (`desktop/live_check.py`, `OCULIZ_LIVE_CHECK=yes`) because
  the shell can't serve a backend on another port (F219).

## Recipes

Code-built shortcuts for the known part of a task, with no model call: a
flight-search link built from the user's words, a site's own search URL for
"search X for Y". A recipe gives commands, and they go through Check like any
other. UIX-C owns them.

## Types (UIX-0, `backend/companion/autopilot/`)

| File | Holds |
|---|---|
| `types.py` | `Tier`, `Lane`, `CommandKind`, `REQUIRES`, `DRIVER_KINDS`, `KEYS`, `Source`, `ExpectedChangeLike`, `Command`, `Control`, `Observation`, `ActResult`, `Verdict`, `TaskLimits`; the reserved names |
| `errors.py` | reason codes, one line each for the user (`LINES`), `TO_USER` |
| (UIX-Z, Z2) | `errors.DECIDE_FAILED` (`decide_failed`): the model couldn't be reached, so the task stops with "I couldn't reach the AI just now, so I stopped here." The loop's own code; a Driver never returns it (`tests/ui_driver_contract.py`, `test_every_reason_is_a_contract_code_and_never_decides`). The one contract change Chetan allowed in Z2. |
| (UIX-T, T1) | `Control.destination`: a link's full URL, or None when the lane doesn't know (F241; Chetan's OK, 11 December 2026). The web snapshot fills it from the link's resolved href (http and https only); FakeDriver carries it; the desktop lane leaves it None. Check (`tiers._link_findings`) asks before a click whose destination is off the task's hosts, naming the host only, and fails closed for a link with no destination on a page off those hosts. `tests/ui_driver_contract.py` (`test_a_destination_is_a_url_or_unknown`). |
| `driver.py` | the `Driver` protocol |
| `fake_driver.py` | `FakeDriver`, scripted, for tests |

`Driver`: `lane`; `async observe() -> Observation`;
`async act(command) -> ActResult` (never raises for a refusal);
`async find(fingerprint) -> Control | None` (role, name, tree path, never a
pixel position: `platform/fingerprint.py`); `pause_requested()`;
`stop_requested()`; `async close()`, which does nothing when called again.
Every driver passes `tests/ui_driver_contract.py`.

`Command.expect` is typed `ExpectedChangeLike`, a protocol with F120's fields:
`expected_change` (one of `EXPECTED_CHANGE_KINDS`, or ""), `match` (a window
title or control name that shows the change happened) and `name` (the
control's name). It does not import F120. UIX-A connects the two once F120 is
merged; F120 keeps them as a plan step's meta dict.

**Reserved:**

- the setting `autopilot_enabled` (default off, no UI yet);
- the profile name `autopilot`, in `profiles.RESERVED` but not in `PROFILES`,
  so it can't be routed;
- the trace step `autopilot`, with the fields `command` (redacted: kind, ref,
  text length, a URL's host only), `tier` (read, change, ask or never),
  `model_called`, `tokens`, `cost` and `ms`.

The trace never holds typed text, page text or profile values, as for the
rest of the turn trace.


## The user's own browser (PR B, option d, 12 December 2026)

`autopilot_browser` (settings.json, click-only, default `own`): `own` is Oculiz's own browser window (the web lane's
`WebDriver`); `yours` is the user's default browser, driven through the screen like "Do it for me"
(`autopilot/browser/driver.py`, `BrowserDriver`). No extension, never remote debugging.

- **Start**: the tab the task already opened (its working state's page, with a supported browser in front), else code
  opens the task's page or the site the words name in the default browser through act() and the gate, and waits for
  its window (5 s). Supported: Safari, Chrome, Edge, Arc, Brave (macOS); Windows Chrome and Edge once the UIA page read
  exists. Anything else: "I can only drive … so I'll use Oculiz's window." and the own window. It binds only to a
  window whose page is on the host the task opened (www. ignored): never just any tab in front. A default browser it
  can't drive (Firefox) gets the page opened there first, then the fallback opens it again in Oculiz's window: two
  copies, accepted for now.
- **Observe**: the browser window's controls inside its web area only (`platform.browser_page`: the AXWebArea's rect
  and AXURL; read only) and the page URL as `Observation.where`, so the domain rules, visited sites and the 3-domain cap
  are the web lane's. An unreadable URL hands the task over every time ("I can't tell which site this is, so I've
  stopped here."); no approval can cover an unknown site.
- **Act**: click, type, select, wait_for: the desktop ladder (Accessibility, then the shell's click, then the keyboard;
  through act() and the gate; verified). key, scroll, back, open url: through act() and the gate (`gated.Gate`), then
  the Rust shell's `browser_input` op (its own key list; phase 5's `key` op stays space, return and tab), only while
  that browser is in front, focus is inside its page and no secure input field is active; back presses the browser's
  own Back button first; open url sets the address field's value by Accessibility, then Enter (no field found:
  not_supported; never a synthetic cmd+L).
- **Away**: another window in front, or the tab changing (title, host) without an action of ours, pauses; the loop's
  away card asks carry on / stop. Moving the mouse or typing pauses; Esc and "stop" stop.
- **AXManualAccessibility**: Chromium browsers show the page's tree only with it; set on the bound browser while the
  task runs and put back to its previous value when the driver lets go (a finally: a cancel or an exception too).
- **Trace**: `browser` {mode, setting, bundle}; URLs only as their host.


## Your screen only (H1, 15 December 2026)

Chetan's "your computer" mode: Autopilot works only on the user's own screen, in the apps they already have, and never
opens a window of its own. Oculiz's own browser window (the web lane's `WebDriver`) is no longer a task target, and the
`autopilot_browser` setting and its Settings row are gone. The sections above about Oculiz's own window describe the
past; the `web/` package stays for its own tests until it is removed.

- A web task (a site the words or the intent call name, or the task's page) runs in the user's browser, in the tab the
  task opened (`BrowserDriver`).
- A task in an app, or a browser whose page can't be read (Firefox, others, Windows), runs in the app in front
  (`DesktopDriver`; H0's screenshot and `click_at` where its tree gives nothing usable, H2).
- A supported browser that isn't on the task's page is never driven. Nothing to drive: one line ("I can't do that on
  your screen from here …"), nothing opened. A play turn stops on its results page, as before.
