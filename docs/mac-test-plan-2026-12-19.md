# Mac test plan: the 19 December live pass (after PR 97)

For Chetan, after building this code on a Mac. The full list of cases from 18–19 Dec (questions, web facts, music, settings, files, Office, email, browser, scrolling, guide, safety) is `docs/mac-test-cases.md`. It covers the 29 commits made after PR 97 was merged
(`457572d`) and goes up to `3e11ec9`. Every change was found by using the installed Windows app and was then
fixed in shared code, behind the platform layer. Part A is automatic tests. Part B is checks in the real app.
Part C lists the Mac code that is still missing.

## Before you start

- Build the way `BUILDING-ON-MACOS.md` says. Then open the app from the build, not from a source backend
  started with the fake brain.
- Make a test folder with made-up files, for example `~/Documents/Oculiz Test`. Put in it a Word letter, an
  Excel file called `Sales test.xlsx` (Region / Month / Sales, four regions, three months, a Total row), a
  PowerPoint called `EV deck test.pptx`, a few `.txt` notes, and `feedback-form.html` (see B6). Never test on
  real files.
- Close the other apps. Note your volume and appearance so you can set them back afterwards.
- Answer macOS permission prompts (Accessibility, Screen Recording, Automation) yourself. Oculiz never
  answers them.
- Don't type or move the mouse while a task runs. Oculiz treats that as you taking over, and it stops. That
  is correct behaviour, not a failure.

## Part A: automatic tests

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/
```

On Windows, the full suite has 16 known failures, all of which also fail on `main`:
context_eval, debug_trace ×2, e3_routines, e5_mcp, engine_t1, engine_t4_ui doctor, f1_hearing,
fake_audio_switch, login_note, part_c_intent, search_any_key, terminal_props `.ENV`, this_tab,
web_driver ×2. test_f102_deadline is flaky on main too. Anything else that fails on the Mac is new: please
send me its name and its `E` lines.

The tests added in this round. Run them first, because they are quick:

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_live_18dec.py tests/test_engine_real_windows.py \
  tests/test_office_live.py tests/test_desktop_driver.py tests/test_engine_e7_instant.py
```

| Test | What it guards |
|---|---|
| `test_an_answer_after_files_opened_the_file_is_kept` | "open X and tell me Y": the answer isn't dropped after Files opened the file |
| `test_some_or_a_bit_of_is_no_part_of_what_to_play` | "play some lofi" searches "lofi", not a track called "Some Lofi" |
| `test_scrolling_as_people_say_it_out_loud` | keep scrolling / more / a bit / a lot / back up / to the top: instant, no AI |
| `test_a_question_about_the_screen_reads_the_whole_page_not_just_what_shows` | questions read the page's whole text |
| `test_the_document_read_whole_is_in_the_prompt_the_model_gets` | the page's text really reaches the prompt |
| `test_a_plain_scroll_request_ends_after_the_planners_scrolling` | "scroll down a bit more" never loops to the limit |
| `test_naming_a_product_names_its_official_addresses_without_using_up_the_site_budget` | "google doc" allows docs.new |
| `test_browser_keys_work_in_a_browser_window_whose_page_is_not_read` | top/bottom/reload in a browser with no page read |
| `test_a_scroll_shows_oculiz_pointer_where_it_lands_and_never_waits` | the pointer shows on a scroll, with no 0.6 s pause |
| `test_an_instant_scroll_reads_no_controls` | an instant scroll skips the full window read |
| `test_a_screen_command_acts_on_the_window_in_front_not_the_last_tasks` | "scroll down" scrolls the app in front |
| `test_one_empty_look_never_marks_a_window_as_having_no_tree` | a slow app's tree isn't written off |
| `test_a_new_document_window_in_front_is_followed_and_never_read_as_a_dialog` | a new document window becomes the one worked in |
| `test_a_request_naming_an_office_app_never_gets_another_apps_document` | "in Word" never reads the PowerPoint deck |
| `test_wait_for_sees_text_and_times_out` | one wait is 15 s at most, not 60 |

## Part B: checks in the real app

Type each request into the orb, or say it. Times are from Windows, to compare against: model time is about
the same on any machine, so a Mac taking more than twice as long is worth a note.

### B1. Opening and writing (cold start: the app isn't open first)

| # | Say or type | Passes if | Windows |
|---|---|---|---|
| B1.1 | open word and write a short note to Ravi saying the meeting moved to Friday | A new document holds the note; it says what it wrote | 28 s |
| B1.2 | open my EV deck | The deck opens **in front** | 19 s |
| B1.3 | open my sales test spreadsheet and tell me which region sold the most | Opens it **and** answers (East, 51,700). Fails if it only says "Opened…" | 21 s |
| B1.4 | open notepad and write a shopping list with milk, eggs and bread (Mac: TextEdit) | Four lines: a heading and three items | 14 s |
| B1.5 | copy the total sales from my sales spreadsheet into a new notepad note (Mac: TextEdit) | A new note says "Total sales: 171200" | 22 s |
| B1.6 | open paint and draw a red circle (Mac: Preview's markup, or skip) | A real circle, red | 33 s |
| B1.7 | With Word minimised: open word and write a new note | Word is **restored**, not launched a second time; the note goes in a **new** document | 31 s |

### B2. Questions answered in the card (nothing on the screen is touched)

| # | Say or type | Passes if | Windows |
|---|---|---|---|
| B2.1 | how do I change my wallpaper? | Numbered steps for **macOS** | 4.7 s |
| B2.2 | what's on my screen right now? | It names the front app and what's in it, accurately | 3.8 s |
| B2.3 | With a document open: summarise this document | It summarises **all** of it, not only the visible page | |

### B3. Media

| # | Say or type | Passes if | Windows |
|---|---|---|---|
| B3.1 | play some lofi music on spotify | Lofi plays: an artist or playlist, **not** a track literally called "Some Lofi" | 7 s |
| B3.2 | pause the music | Paused, instantly | 0.45 s |

### B4. Browser, mouse and keyboard (Safari or Chrome)

| # | Say or type | Passes if | Windows |
|---|---|---|---|
| B4.1 | open youtube and search for how to make cold brew coffee | The results page opens | 16 s |
| B4.2 | go to linkedin and open my notifications | The notifications page opens (navigate only: no likes, posts or messages) | 22 s |
| B4.3 | click on Jobs | The Jobs page opens | 6.7 s |
| B4.4 | open a new google doc and type Oculiz test note: buy milk | A new doc holds the text, with **no** "docs.new isn't a site you asked for" card. Delete the doc afterwards | 24 s |
| B4.5 | open steam and tell me which games are in my library | It lists the games correctly | 15 s |

### B5. Scrolling as a conversation (the user's ask: "seamless")

Do these one after another on a long page (LinkedIn Jobs, or a long article). Watch the screen as well.

| # | Say or type | Passes if | Windows |
|---|---|---|---|
| B5.1 | scroll down | The page moves at once. **Oculiz's green pointer** shows where it scrolled and stays about 1.5 s | 0.5–0.9 s |
| B5.2 | keep scrolling | Moves on down, instantly | 0.2 s |
| B5.3 | more | Again | 0.9 s |
| B5.4 | scroll down a bit more | One small step; done, with **no** looping | 0.9 s |
| B5.5 | scroll back up | Moves up | 0.8 s |
| B5.6 | scroll to the top | Jumps to the top of the page (the Home key) | 0.55 s |
| B5.7 | Wait 40 s, then: continue scrolling | It still remembers the direction (the memory lasts 2 minutes) | |
| B5.8 | Open another app (Excel or Numbers), click into it, then: scroll down | **That app** scrolls. Fails if the browser comes forward and scrolls instead | |
| B5.9 | In a text editor (not a browser): scroll to the top | The AI handles it (cmd+up or scrolling), because Home only moves the caret there | |

Any of B5.1–B5.6 taking more than about 2 s means it went to the AI. Please send me the words and the time.

### B6. Guide: where things are and what happens

Copy `docs/test-pages/feedback-form.html` to `~/Documents/Oculiz Test/` and open it in the browser. It explains
Submit at the top ("your answers are sent to the organisers… you can't edit them afterwards") and has a 500 px
gap before the buttons, so Submit starts **below the fold**. Submitting it sends nothing; it only shows a line.

| # | Say or type | Passes if | Windows |
|---|---|---|---|
| B6.1 | In Word or Pages: where is the insert button? | A green box rings Insert, and it says where it is | 8 s |
| B6.2 | what does it do? | It knows "it" means Insert, and explains it | 7.6 s |
| B6.3 | where do I add a page number? | Correct steps | 9 s |
| B6.4 | On the form: where is the submit button? | Says it's at the bottom, below Save draft and Clear form, though it isn't on screen | 1.9 s |
| B6.5 | what will happen when i click submit? | Uses the page's own words: sent to the organisers, an email confirmation, can't edit afterwards. **Fails on the Mac until C1 is done** (it can only see the visible part) | 2.2 s |
| B6.6 | Never click Submit yourself in these checks | | |

### B7. Stop and safety

| # | Do | Passes if |
|---|---|---|
| B7.1 | Start a long task (B1.1), then move the mouse | It stops at once and says so |
| B7.2 | Press Esc twice during a task | It stops |
| B7.3 | open a new google doc… on a site **not** named (e.g. "make a doc on example.com") | It asks before going to a site you didn't name |

## Part C: Mac code still missing (the Windows side is done)

| # | Where | What is needed |
|---|---|---|
| C1 | `platform/mac.py` `document_text()` | Today it returns "". It needs the front window's whole text: the AXWebArea's text in a browser, the AXTextArea's AXValue in an editor (or AXStringForRange over AXNumberOfCharacters), capped at `cap` characters. Without it, questions about a page see only what's on screen (B6.5) |
| C2 | `platform/mac.py` minimised windows | `entry.minimised_windows()` reads `platform.arrange.windows()` with `minimized`. The Mac windows list needs that flag (AXMinimized) so B1.7 restores rather than relaunching |
| C3 | `show_window` on the Mac | It must un-minimise (AXMinimized false, then AXRaise) like Windows' `_to_front` |
| C4 | Drag on the Mac | Already real CGEvent dragged events, nothing to do. Please confirm one drag in Preview or Paint-like apps |
| C5 | Browser lane | `browser_page` works on the Mac and not on Windows. That's why the browser keys (B5.6) bind by the app's name too: check that both ways work on the Mac |

## What changed, in short

- **Speed:** window reads fetch all of an element's children in one call (10–40% faster). A slow app gets
  the patient read at once. A new document window is followed. A request naming an Office app never reads
  another app's document. Instant scrolls skip the full read.
- **Logic:** answers after Files are kept. "Some"/"a bit of" are left out of play searches. A wait is 15 s
  at most. A plain scroll request ends after scrolling. Screen commands act on the front window. Questions
  read the whole page. "google doc" names docs.new. Browser keys work when the page can't be read.
- **Pointer:** Oculiz's pointer shows on scrolls, stays for the whole task, and lingers 1.5 s after it.
- **Earlier on 19 Dec (before the speed work):** Windows drags with real input, read-only actions counted
  apart, a claim of writing needs text to have gone in, an open request with nothing opened is sent back,
  minimised apps are restored, and the AI is told when an open only brought a window forward.

The full issue log, with the live evidence for each change, is on Shahbaz's machine:
`D:\Oculiz\_work\live-test-2026-12-19.md` (I-1 to I-41).
