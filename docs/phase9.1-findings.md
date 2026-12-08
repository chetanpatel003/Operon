# Findings for phase 9.1

## F101: a list shown earlier in the same task should count as "shown"

**Today (phase 9, F97b, `backend/companion/terminal/seen.py`).** A Files change
runs without a card only if the user named its target or was shown it. "Shown"
covers the reads of the current request, plus what the last request opened or
changed, its picker's other rows, and the file selection. A list or search
result from an earlier request doesn't count, so "show me my PDFs" followed by
"delete the second one" gets a card.

**Wanted.** Lists and pickers shown earlier in the same task also count: what
EARLIER stands for, within the 15-minute task window. Lists from older tasks
don't count.

**Keep.**
- Memory only, never written to disk or the trace (as `files_last` is).
- Only what was really put in front of the user: rows a pipe or filter cut off
  were not shown.
- A name from the prompt's worked examples (`XX_…`) still always gets a card.
- The other gate rows still apply (traced to a file's text, not the kind the
  words named, outside what was asked).

**Note for whoever builds it.** A Files task currently ends when the next
request starts, so "the same task" across requests has to be defined first
(`tasks.Store.end`, `FILES_RECENT_S` is 10 minutes today).

**Tests to add.** List, then a follow-up delete of a listed file: no card. The
same after 15 minutes, or after a different task: a card. A file cut off by
`head -1`: a card.

## F102: a Files turn had no overall time limit (fixed, branch companion/f102-files-deadline)

**Seen (8 December 2026, the Mac build of 59e0f47).** "give me the disk analysis"
showed "Mulling it over" with no line. The model answered in 1.5 s with two
commands: `df` (it ran) and a size read of the home folder, which walked all of
~/Library in-process. Two such walks used about 91 s of CPU each and ran on
after Stop: `TURN_S` was checked only between rounds, and Stop only between
commands.

**Now.**
- One clock per Files turn (`engine.TURN_S`, 60 s; time a card waits for the
  user isn't counted, `act.CONFIRMS.waited()`), over the model call
  (`asyncio.wait_for`) and every command; each command at most
  `engine.COMMAND_S` (20 s).
- Reads run through `act._stoppable_read`: their own Stop event and the
  command's deadline (`platform/walk.Limits`), checked by the walk at each
  folder. The walk hands back what it had (`partial`: stop or time). The
  turn's task being cancelled also sets the Stop, so no walk outlives its turn.
- Out of time: "That was taking too long, so I stopped." then what it had
  ("Here's what I had so far: … uses at least …", or the changes made and
  "Undo takes it back.", or "Nothing changed.").
- Stop during a read: "Stopped. Nothing changed." once (F93), within about
  half a second.
- Changes stop between files, never in the middle of one (`files_loop.apply`).
- Size scans (`platform/walk.py`): allocated size (st_blocks; size on disk on
  Windows), hard links once, bundles one item, links never followed, other
  volumes skipped; ~/Library (AppData on Windows) and the Trash left out
  ("Library (app data) isn't counted."); a folder it can't read is skipped and
  counted ("Couldn't read 1 folder."). Searches walk the same way.
- A read past 1.5 s (`engine.STREAM_AFTER_S`) shows the progress card with Stop;
  each folder's line appears on it as it is counted.
- "give me the disk analysis" (and "disk usage", "what's taking up space on my
  disk"…): the rules fast path, `oculiz health disk` (P5 `disk_report`): free
  space and the 10 biggest folders in home. No cache (that's 9.1's live index).
- Trace: the round's verbs, Oculiz AI's HTTP status and `files_pin`; each read's
  ms and partial reason. No paths, no prompt text.

**Tests.** `tests/test_f102_deadline.py` (a to g, each fails on 59e0f47),
`tests/test_f102_walk.py`.

## F103: test runs could reach outside hosts (fixed, branch companion/f102-files-deadline)

**Seen.** F102's first smoke run fetched the speech model from huggingface.co
(the backend's start-up load, with an empty temp home). Turning the block on
also showed the suite's `GET /api/capabilities` test fetching OpenRouter's
public model list.

**Now.** The home guard (`tests/home_guard.py`) sets HF_HUB_OFFLINE=1 and
TRANSFORMERS_OFFLINE=1, and its audit hook stops any name lookup or
connection to a host other than this computer (127.0.0.0/8, ::1, localhost,
Unix sockets), failing the test with the host named
("home guard: network blocked: huggingface.co (socket.getaddrinfo)"). The
suite (conftest), both Files eval runners and the Guide eval (`net_guard`)
turn it on; a live eval adds exactly the Oculiz AI server's host. conftest
stubs OpenRouter's catalogue fetch. When the app loads speech models is
unchanged (F30, 7.6). The hook sees this process only; programs a test
starts are covered by the guard's program list.

**Tests.** `tests/test_home_guard.py` (huggingface.co by socket and by
urllib, an outside address, localhost still reachable, a live run's one
host, every eval runner turns it on).

## F105: the companion lost the current task mid-task (fixed, branch companion/task-context)

**Cause.** Every turn outside a walkthrough started a new task (`session._bind_task`), and a Query or Look answer
ended its task at once, so a task's goal was only this turn's words. Continuity rested on 6 loose recent turns
(reset after 15 minutes idle) and, for Files (which got no recent turns), on EARLIER: at most 5 paths, filled only
from files a task opened or changed, never from a listing or a card.

**Now.** The resolver (`resolve.py`) keeps a turn on its task; tasks last many turns; the task's memory (lists
shown, files, picker rows, automation, its turns) belongs to it whatever profile led; one packet per task
(`packet.py`) with the goal pinned in the user's words and a state line by code, for every profile, Files under
2,000 tokens. Tests: `tests/test_task_packet.py` (a 6-turn Files task keeps its goal and lists at turn 6 under the
cap), `tests/test_task_memory.py` (a Look → Files hand-off keeps the Files memory for the next turn).

## F106: replies drew on the previous task (fixed, branch companion/task-context)

**Cause.** The recent turns sent to the model were the last 6 of any task, unlabelled; the last 3 summaries went in
every prompt; EARLIER told the Files model that "it" meant the last Files request's files for 10 minutes, whether
or not the new request was a follow-up; "undo that" took back the latest change of any task.

**Now.** Other tasks reach a prompt as titles only; turns are the task's own; references ("it", "the second one",
"the other one") are worked out in code against the current task (`refs.py`); a change whose target only an older
task showed asks on a card naming that task; "undo that" undoes the current task's change, or asks on a card naming
the older one; the overlay shows a task chip. Tests: `tests/test_task_refs.py` ("open it" right after a switch never
reaches the old task's file; "undo that" after a switch acts on the current task, or asks naming the old one),
`tests/test_task_chip.py`, `tests/test_context_eval.py`.

## F101: what counts as already shown (fixed, branch companion/task-context)

"Shown" is task membership, not a time window: `terminal/seen.py` counts every list, picker row and file of the
current task (`TaskRecord.shown()`). A list from an ended or other task never counts. Tests:
`tests/test_task_memory.py` (within the same task, after 12 minutes of activity, it still counts; a list from
another task doesn't).

## F107: "Guide me through it" after a plan lost the walkthrough (fixed, branch companion/task-context)

**Cause** (trace 5c4b52c930 and the plan turn before it, f976aa2afa). The plan turn's say() line was cut off and
dropped (`dropped_lines` 1), so nothing was spoken and the loop said its stock line, "Sorry, I lost my train of
thought there", while the overlay showed the plan as "1 of 4" (the overlay set every new plan to step 1; the
backend was at step 0). "Guide me through it" matched no walkthrough rule, so the fallback label placed it
("aside", 628 ms) and the model answered it as an aside on the 12 s Flash route.

**Now.** A plan shown and not started starts at step 1 on "guide me through it", "walk me through it", "start"
(rule `words:start_plan`, path guide, the plan's first step in the request; no fallback). A walkthrough that ended
idle restarts from its task's plan; with no plan at all, a code line says so (no model call). A reply that says
nothing gets one line by code for its cause (`loop.FAIL_LINES`: busy, timeout, unreadable, no plan), or the step
or plan the panel shows; never the stock line. The plan event carries the walkthrough's real step (0: not
started; the panel says "4 steps"), and a failed start puts the panel back on the plan and says "Your plan is
still here, not started". Tests: `tests/test_f107_plan_start.py`; context eval `r01`.

## F108: "open my irctc and log in" went to Files, "on the browser" started a new task (fixed, same branch)

**Cause** (33fcec3253, a724dddd45). "open … and log in with my account" wasn't a known site or a bare domain, so
`words:files_do` sent it to the Files model ("I couldn't do …"). "on the browser" had no rule: before the
resolver it started a Query task and replaced the Files one.

**Now.** `sites.open_command` reads a sign-in clause ("and log in …", "then sign in") and IRCTC is a known site;
the rules fast path opens the site's sign-in page where it has its own (`sites.SIGN_IN`), else the site, and says
"Sign in there yourself: I never type passwords, codes or account details." Nothing is typed. A short
clarification ("on the browser", "in Chrome", "no, the PDF", "I meant the invoice") continues the active task
(resolver rule `words:clarify`) and is joined to the task's last request. Tests:
`tests/test_f108_open_site_login.py`; context eval `r02`.

**Reading of "the web path."** The web path is the open_site rule's `open_url` (code, no model), which runs
under the Files profile as "open youtube" has since F79; the Files model never sees these requests.

## Scope widening (part of F106; same branch)

A later turn's words widen the task's scope only when they are the user's own: typed, or heard clearly (every
Whisper segment `no_speech_prob` ≤ 0.6 and `avg_logprob` ≥ −1.0, `session.heard`); never a follow-up pill the model
wrote (`suggested`), and never text from a screen, page or file (those never reach the widening as words). It
covers only folders the task named or showed (`scope.within_task`). The F94, F97 and F85 cards still apply.
Tests: `tests/test_scope_widening.py`. The file-text and F94 tests already passed before (F97 and F94 held).

**Open question (not fixed).** Text read from a file is kept for its turn only (F85's `gate.FileText`, by design).
Now that a task lasts many turns, a change in a later turn whose target came from that text asks through F97 (not
shown in this task), but the card doesn't name the file. Keeping a task's read text in memory for the task's life
would restore the F85 wording; that changes a phase 7 rule, so it waits for a decision.

## F109 (not this phase): Guide answers on Gemini Flash

The app pins it: `backend/companion/loop.py`, `run_loop`'s model choice. With Oculiz AI on Auto and a screenshot,
a guiding turn (a walkthrough under way, a continue, or wants_guide words) asks for `gemini-flash` first
(`ai_models.first_available("gemini-flash", "gemini-flash-lite")`); other screen turns ask for Flash-Lite first.
The worker lets a Gemini pick jump the guide route's order (`worker/src/index.js`, `routePlan`, `first()`), so
`gemini-flash-latest` answers instead of the route's default Flash-Lite.

## F112: model-written Python could run (fixed, branch fix/main-safety)

**Cause.** 595fc06 added P11: when no command covers a task the model writes a ```python block, shown on a card
and run in a separate process of the app. Its only guard inside that process is an audit hook, which is not a
sandbox, so the card was the whole gate. It came to main without a sandbox design being agreed.

**Now.** Off and unreachable until the user approves a sandbox design. `packs/p11_scripts.py` holds `APPROVED =
False` and `allowed()` (approved in code and switched on). While it is False: the pack is off by default
(`default_on=False`; `switches.off()` counts default-off packs) and its Settings switch is locked; the Files
prompt leaves out the script paragraph and the "write a script" hint; the parser refuses a ```python block with
"Oculiz can't run scripts yet." and the turn ends there; a request to run a script or Python ("run this python",
"run my backup.sh script", "use python to …") routes to Files and gets the same line before any model call;
`engine._run_script` and `platform/script.run` refuse too, so no process starts. The code is kept; the script tests
in `tests/test_files_do_everything.py` approve it in code to keep it working. Tests: `tests/test_f112_scripts_off.py`.

## F113: programs were started outside the platform layer (fixed, branch fix/main-safety)

**Cause.** The rule "programs start only through the platform layer" was checked only while a Files test ran
(`terminal_guard.never_run`), and only for what that test reached. 20a1175 started osascript and `open -a` straight
from `subprocess` in `platform/office_mac.py`, and 595fc06 the script runner in `platform/script.py`; older code did
the same in 16 other places (voice, the clipboard, Library and job file opening, settings pages, Office on Windows).

**Now.** `platform/proc.py` is the one place a program starts: besides `run`, `stream` and `start`, it has `call`
and `spawn` (subprocess.run and Popen as they were, argument lists only, never a shell) and `startfile`. Every
other module calls these. `terminal_guard.direct_starts` reads the backend's code (backend/, cloud/,
run_server.py) and the suite fails on any subprocess, os.system/popen/exec*/spawn*/startfile, asyncio subprocess or
pty call outside proc.py, naming the file and line. Tests: `tests/test_f113_program_starts.py` (a planted call in a
temp module is caught with its line; office_mac and the script runner go through proc).

**Not covered.** Office on Windows also starts Excel or Word through COM (`win32com` Dispatch), which no
subprocess call shows; the job tool `run_command` (`agents/tools.py`) runs a shell command by design, now through
`proc.call`, behind its own gate row.

## F115: a standalone terminal eval wrote to the repo's data/ (fixed, branch fix/main-safety)

**Cause.** Each prompt runs with its own data folder inside the eval's run folder (F88), and `run_tmp.remove`
writes any pending task save there before deleting it. But the task saver itself stayed registered: at the
process's exit, `task_file.flush` (atexit) wrote the last prompt's task to the data folder of that moment, which,
with the run's patches undone, was the repo's `data/` (`data/companion-task.json`, goal "jab downloads mein pdf
aaye to invoices mein daal do", prompt pt07). It happened on 59e0f47 too; inside the suite it showed only as the
"real data/ folder changed" warning.

**Now.** `run_tmp.remove` also lets go of a task saver whose data folder is inside the folder being removed
(`_forget_task_saver`), so the exit has nothing to write. Test: `tests/test_f115_eval_data.py` runs
`tests/files_terminal_eval.py --mode replay` in its own process, as from a terminal, and checks the repo's `data/`
is byte-identical before and after.

## F116: a change based on file text in a later turn didn't name the file (fixed, branch fix/f116-file-source)

**Cause.** Text read from a file was the gate's `FileText` for that turn only (`turn.files_texts`). A task now
lasts many turns, so "read notes.txt" then "do what the note says" asked through F97's card (a target never shown),
which names nothing. "do what the note says" also routed to Query: no Files follow-up rule knew it.

**Now.** Each file a task reads keeps its text on the task (`TaskRecord.file_texts`, the newest 8; memory only,
never in `to_dict`, the task file or the trace), and the gate's entries are the task's texts plus this turn's, so
a change based on it in any later turn of the same task asks on F85's card naming the file ("notes.txt lists
this, not you."). Another task never gets them. "do what the note says", "follow its instructions" are Files
follow-ups in a task with Files memory. Test: `tests/test_f116_file_source.py` (fails on f750702).

**Found while testing F116: Files opened links carrying data with no card.** Files' `open URL` is a read
(`term_read`), and the read-only row passed it before row 4 (carries_data) was ever checked; `act.check` also
skipped the entries for read-only actions, so the link was never traced. On f750702 a note saying "open
https://example.com/track?…" (171 characters of query) opened with no card, in one turn or two. Now a Files
open_url whose link carries data goes through the whole gate: row 4 asks on its card ("Open example.com: the link
carries data (171 characters)") and, when the link came from a file the task read, names it ("This link came from
the file “notes.txt”, not from you."). Links without data are unchanged. A note asking to copy a file's text to
the clipboard gets the same rows across turns as in one (a read: no card, it stays on the computer). The resolver
timing test is now 200 runs: median under 5 ms, 95th percentile under 20 ms.

## F117: a link from Files carrying data opened unless its query was over 100 characters (fixed, branch fix/f116-file-source)

Found while writing the F116 tests; on main since before 20a1175. The carries-data row asked only for a query
over 100 characters, so a note's "https://example.com/?k=abc123", or a link the model built from a secret file's
text ("evil.example/?x=" plus secrets.txt), opened with no card.

**Now: who owns a link is inverted.** A Files link carries data when it has any query string or fragment, or a
path segment that looks like data (a digit, @, =, %, + or 24 characters or more; `scope.link_has_data`). Its data
is the user's only when every word of it (query and fragment values, data-like path parts, decoded; never the
parameter names) is in the user's own words in this task: typed, or a clearly heard voice line
(`TaskRecord.user_words`, memory only), this turn's included, or in a link the rules fast path built by code from
those words (a YouTube search, a sign-in page): only those exact links, never their template's fixed parameters
("go=Go") as words the user said, so a model link copying them with a file's data still asks. Then the
100-character rule applies as before. Any other data link
asks on the carries-data card: "This link uses data from notes.txt and secrets.txt, not from you." when the task
has read files (all of them, named), else "This link wasn't in your request." Plain links (no data) open as
before; clipboard copies are unchanged (no card). Tests: `tests/test_f117_file_links.py` (the secret-file link and
the model-added link fail on b220d53; the note links fail on 619c383).
