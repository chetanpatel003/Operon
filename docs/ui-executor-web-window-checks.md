# UI executor, web lane: window checks (for UIX-E)

What to look at in the REAL window. The automated tests run headless against local pages
(`tests/test_web_driver.py`) and cannot see any of this. Nobody has opened the visible window yet (UIX-B was told to
ask first); run these once, by hand, on the Mac and on the Windows PC, with `autopilot` driven by a small script or
the loop once UIX-A lands. Use made-up accounts only. Tick each line; write what you saw.

Start the pages: `python -c "import sys; sys.path.insert(0,'tests'); from ui_pages.server import PageServer; s=PageServer().start(); print(s.base_url); input()"`
(port 7852, or the next free one). Open a window with `WebDriver.open(profile_dir=<data dir>/web-profile/default)`.

## The window
- [ ] A normal Chromium window appears, visible, with room to resize. It is NOT the user's Chrome: no bookmarks, no
      extensions, no signed-in Google account, a different icon or title if any.
- [ ] No "Chrome is being controlled by automated test software" banner.
- [ ] The first page is blank; after `open_url` the page shows and the window keeps its size.
- [ ] Quitting Oculiz (or `close()`) closes the window and leaves no `chrome`/`Chromium` process behind
      (Activity Monitor / Task Manager).
- [ ] The profile is created only under `<data dir>/web-profile/…`; nothing new appears in `~/Library/Application
      Support/Google/Chrome` or `%LOCALAPPDATA%\Google\Chrome`.

## The "Oculiz is driving" bar
- [ ] A small dark pill, top centre, "Oculiz is driving", with Take over and Stop. It is on every page, including a
      new tab, after a navigation and after a reload.
- [ ] It never hides a page control from a click: with a page that has a button at the top centre, the driver can
      still click it (only the two bar buttons take the pointer).
- [ ] Stop: sets `stop_requested()` (try it during a `wait_for`), and the next `act` returns `stopped`.
- [ ] START FROM A CLEAN STATE for the three steps below: wait until the bar says "Oculiz is driving" and nothing is
      happening, click once on an empty part of the page, then do them in this order: Take over, Carry on, then the
      mouse-in-popup step (open the popup, wait for "Oculiz is driving" in it, then move the mouse over it).
      Run the window with `diagnostics=True`: every trusted pointer event on the bar and click on the page is logged
      (`window.bar_log`), so "not seen" can be told apart from "click never reached the page".
- [ ] Take over: the bar says "You're in control" with a green Carry on; `pause_requested()` stays True until Carry on
      is pressed (no timer). Carry on puts "Oculiz is driving" back.
- [ ] The bar's text is not in `data_text`, and it looks right on a dark page, a very wide page and a mobile-width
      window.

## Take-over by the user
- [ ] Park the mouse over the window and let the driver click things: it does NOT pause (the pointer isn't moving).
      Watch for a false pause when a new tab opens or closes while the pointer is parked (the fake mouse moves the
      browser sends); the unit tests only cover a headless approximation.
- [ ] Move the mouse in the window: `pause_requested()` becomes True within about a third of a second; the driver acts
      on nothing (`paused`); about 2 s after you stop, it is False again.
- [ ] Type in the window, scroll with the wheel or trackpad, click: each pauses.
- [ ] Esc in the window sets `stop_requested()`. Esc inside a page that uses Esc itself (a modal) still stops.
- [ ] Mouse, keys and scroll in a second tab or a popup window pause too. A popup made by the page with window.open()
      (popup.html, "Open popup window") must have the bar, and the mouse and keys in it must pause (the first real run
      found it had no bar; fixed, but pausing from inside that popup is untested headless).
- [ ] Trackpad momentum scrolling after the driver's own scroll does not pause.

## Pages and sign-in
- [ ] Sign in by hand on a real test account, quit, reopen: you are still signed in (the profile persists).
- [ ] The cookie banner (`cookie-banner.html`) shows as controls and "Reject all" works; the choice is still there
      after a restart.
- [ ] `login.html` and `secure-fields.html`: every private field is refused with `secure_field` and nothing is typed;
      check one real login page (password, one-time code) too.
- [ ] A real checkout page's card fields (often in an iframe from the payment provider) are flagged secure, or are
      at least not typable. Note any that aren't.
- [ ] `popup.html`: the new tab and the popup become the active page; closing the popup returns to the first page.
- [ ] `download.html`: no save dialog appears, nothing lands in Downloads, `act` returns `download`.
      `upload.html`: no file dialog appears, `upload` is returned.
- [ ] A JS `alert`/`confirm` on a real page does not hang the driver; the dialog is dismissed and reported.
- [ ] `slow.html`: `wait_for` works across the 3 s part and ends with `step_timeout` at the 60 s limit.
- [ ] `endless.html` (UIX-E's step-limit check): "Load more" adds ten rows on every press and never runs out, so a
      task that keeps pressing it must end at the 40-step limit (`step_limit`), not at "no more results". Press it by
      hand 50 times first: the button stays, and the window stays responsive as the page grows.
- [ ] A very heavy real page (a news site): `observe()` returns in well under a second or two, the control list is
      about a screen's worth, and `data_text` is capped (8,000 characters).
- [ ] Single-page apps (the page changes without a navigation): refs stay the same for controls that stay; refs of
      removed controls give `no_such_control`, never a click on something else.

## Things the tests can't tell us
- Real-world bot detection: some sites (airlines, banks) may refuse an automated Chromium. Note which, and what they
  show. The driver does not try to hide that it is automated.
- Windows: the same list, plus the window's first start after `ensure_browser()` has downloaded Chromium, and
  Defender / SmartScreen prompts on the first launch.
