"""The task resolver (F105, F106): which task a turn belongs to, decided in code before routing.

    continue   the active task (a click, a card, "it", "also", "undo that", the same things again)
    new        a new task (a new verb with a new object, "new task", nothing active)
    back       a recent task the words name (its title, a file it listed or opened)

Word rules first, in this order, and in well under 5 ms (`Decision.ms`):

    present            Present mode keeps no companion task
    click              a click on a card, picker, ring, or a walkthrough's Done: continue
    words:new_task     "new task" (said first) forces a new one
    guide_active       a walkthrough is under way: its task (the router asks "Stop that and ... instead?")
    answer             a short yes or no to the question Oculiz just asked: continue
    no_active          nothing active: back if the words name a recent task, else new
    words:names_earlier the words name a recent task's object or title, and not the active one's: back
    words:back_to      "back to ...", "the previous task": the recent task the words fit best, else the latest
    words:reference    "it", "that", "them", "the second one", "the other one", "also", "again", "undo that"
                       (and their Hinglish forms): continue, while the task is under 15 minutes idle
    words:same_object  the words' objects are mostly the active task's: continue
    words:new_object   a verb and an object the active task never had: new
    words:short        a few words with no object and no verb ("ok", "why?"): continue

Anything else is unclear and gets one light-model label (`label`): continue or new, at most 2 seconds. A click
or a card never gets there. No label (no model, a timeout, junk): new. The trace keeps the decision, the rule and
the label, never the words.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass

# Follow-ups PR 2 (intent mode): the decisions code takes itself; every other turn's task is the intent call's to decide
OBVIOUS = frozenset({"present", "click", "click:no_active", "words:new_task", "guide_active", "answer",
                     "words:names_earlier", "words:back_to", "no_active", "skill", "words:resume"})
IDLE_S = 15 * 60  # tasks.IDLE_EXPIRE_S: an older task is no longer "the active one" for "it"

REFERENCE = re.compile(
    r"\b(?:it|its|that|them|those|these|they|also|again|too|undo\s+that|as\s+well|the\s+same|"
    r"(?:the\s+)?(?:first|second|third|fourth|fifth|last|other|next|previous|2nd|3rd|1st)\s+(?:one|ones|file|item)s?|"
    r"(?:the\s+)?other\s+one|this\s+one|that\s+one|"
    r"isko|ise|isse|iska|isme|usko|usse|uska|unko|unhe|inko|inhe|yeh|woh|wo|vo|phir\s+se|dobara|bhi)\b"
    r"|^\s*(?:and|but|or|then|now|what\s+about|how\s+about|ok(?:ay)?\s+and|aur)\b",
    re.I)
BACK = re.compile(r"\b(?:(?:go|going|get|come)\s+)?back\s+to\b|\breturn\s+to\b|\b(?:the\s+)?(?:previous|earlier|last)\s+"
                  r"(?:task|thing|request|one\s+we\s+did)\b|\bwhere\s+were\s+we\b|\bpehle\s+wala\b", re.I)
# F108: a short clarification of the last request ("on the browser", "in Chrome", "no, the PDF", "I meant the
# invoice"): it carries on the active task, with that request (session._resolve joins them).
_CORRECT = r"(?:no|nope|nah|not\s+that|i\s+mean[t]?|actually)"
CLARIFY = re.compile(
    r"^\W*(?:" + _CORRECT + r"\W+)*"
    r"(?:on|in|with|using|via|through|from)\s+(?:the\s+|my\s+|a\s+)?(?:browser|web|internet|chrome|safari|firefox|edge|"
    r"brave|opera|arc|finder|explorer|app|website|site|phone|mac|laptop|computer|pc)\W*$"
    r"|^\W*(?:" + _CORRECT + r"\W+)+(?:the|my|that|this)\s+[\w.'-]+(?:\s+[\w.'-]+)?(?:\s+(?:one|file|folder|version))?\W*$",
    re.I)
CLARIFY_WORDS = 5
# Live, 22 Dec: "Go on. Continue." after a task had stopped started a new task with only those words: it took the
# screenshot again and asked 'Type "Chetan"? That text came from the WhatsApp window, not from you.' Words that only
# say "go on" pick up the task that just stopped (failed, cancelled or cut short), with its own words and permissions.
RESUME = re.compile(
    r"^\W*(?:(?:ok(?:ay)?|yes|yeah|yep|so|now|please|alright|right|hmm|haan|accha|ab)\W+)*"
    r"(?:(?:please\s+)?(?:go\s+on|continue|carry\s+on|keep\s+going|resume|proceed|go\s+ahead|try\s+(?:it\s+)?again|"
    r"finish\s+(?:it|that|the\s+task)|do\s+it|complete\s+it|start\s+again|chalo|karo|aage\s+badho)"
    r"(?:\s+(?:with\s+(?:it|that|the\s+task)|from\s+there|please|now|then|it))*\W*)+$", re.I)
NEW_TASK = re.compile(r"^\s*(?:(?:start\s+)?(?:a\s+)?new\s+task|start\s+over)\b[\s,.:;!-]*", re.I)
_YES_NO = re.compile(r"^\s*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|no|nope|nah|haan|ha|nahi|na|please|go\s+ahead|do\s+it|"
                     r"don'?t|cancel|stop)\b[\s.!,]*(?:please|thanks?)?[\s.!]*$", re.I)

VERBS = frozenset("""
open show find search look list get give tell explain what how why where which who when whats hows can could would
should will is are was were does did do delete remove trash move rename copy duplicate tidy clean organise organize
sort arrange declutter make create new add put place turn switch set change toggle play pause resume stop start install
uninstall download upload send share email check read write type fill print convert merge split compress zip unzip
extract back backup restore eject mount quit close launch run take capture record walk guide help translate summarise
summarize count free empty scan update upgrade connect disconnect pair lock unlock mute unmute increase decrease raise
lower dim brighten find locate keep save edit replace append go navigate visit browse
kholo karo dikhao batao hatao bhejo chalao band dhundo dhundho rakho banao badlo bata dikha khol kar
""".split())
STOP = frozenset("""
the and for with from into onto that this these those them they then than there here have has had you your yours
mine our ours ourselves myself his her hers its it's not but all any some each every one ones please thanks thank
okay yes sure actually maybe anyway just also again too now about over under after before more less most very really much many few lot lots
like want need would could should might must shall can will am is are was were be been being do does did done
file files folder folders thing things stuff item items something anything everything nothing way time today
mera meri mere mujhe hai hain kya kaise kahan aur bhi woh yeh wala wali wale ko ka ki ke se me mein par pe
my me i we us a an of to in on at by or as if so no up out off what how why where which who when
yeah yep yup nope nah alright hmm haan accha
""".split())
# Bug 9 (live, 24 Dec): the yes-words _YES_NO and RESUME already read as filler counted as a task's object: "Yeah. Help
# me with that." was a new task ("yeah" was new to the active one) and "Yeah. Do it for me." went back to it by name.
_PUTS = re.compile(r"\b(?:move|copy|put|send|save|drag|drop|file|rakho|daal|dalo)\b", re.I)
_DESTINATION = re.compile(r"\s(?:to|into|inside|onto|in|mein|me)\s+(?:my\s+|the\s+)?[^,.!?]{2,40}$", re.I)


@dataclass(frozen=True)
class Decision:
    action: str            # continue | new | back | none | unclear
    rule: str
    task_id: str = ""      # the task it belongs to (continue, back)
    label: str = ""        # the light model's label, when it was asked
    outcome: str = ""      # the label call's outcome (label, timeout, junk, error, no_model)
    ms: float = 0.0        # time the word rules took
    forced: bool = False   # "new task" said: the words after it are the request
    text: str = ""         # the request with "new task" taken off

    def trace(self) -> dict:
        d = {"decision": self.action, "rule": self.rule, "ms": round(self.ms, 2)}
        if self.label or self.outcome:
            d["label"] = self.label or None
            d["outcome"] = self.outcome
        return d


def _singular(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def words(text: str) -> set[str]:
    """The telling words: objects, not verbs, pronouns or filler."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if len(w) < 3 or w in STOP or w in VERBS:  # "downloads" is a place, "download" a verb
            continue
        s = _singular(w)
        if s not in STOP:
            out.add(s)
    return out


# Places and kinds say little about which task: "desktop", "pdf" and "txt" are in many. They count only when the
# words have nothing more telling.
WEAK = frozenset("""desktop download document picture music video movie home folder library application
pdf txt png jpg jpeg gif heic doc docx xls xlsx csv ppt pptx zip dmg exe pkg msi app mp3 mp4 mov""".split())


def _overlap(objs: set[str], vocab_: set[str]) -> tuple[int, int]:
    """(known, new) among the telling objects, or among all of them when none is telling."""
    strong = objs - WEAK
    use = strong if strong else objs
    return len(use & vocab_), len(use - vocab_)


def objects(text: str) -> set[str]:
    """The telling words of a request, without where things should go ("move it to Documents")."""
    text = text or ""
    return words(_DESTINATION.sub(" ", text) if _PUTS.search(text) else text)


def _names_mostly(objs: set[str], task) -> bool:
    """The words are mostly about that earlier task (or name three of its things), not one shared word in a long new
    request. Live, 22 Dec: "take a screenshot of this screen ... and send that screenshot on Bitchless Bros in
    WhatsApp" went back to the "find my logo in Downloads" task, because that task had listed a "Screenshot ....png";
    the send ran with the logo task's permissions (open files in Downloads), so every WhatsApp click asked."""
    known, new = _overlap(objs, vocab(task))
    return known >= new or known >= 3


def _new_request(said: str, objs: set[str], mine: set[str]) -> bool:
    """A whole new request, whatever pronouns it has: a verb and several things the active task never had, and fewer
    of its own. Live, 22 Dec: "Now I want you to go to amazon.in, search inner game of tennis, take its reviews
    screenshot and send it to Chetan on WhatsApp" joined the "put Edge full screen" task, because it starts with
    "Now" and says "its"."""
    known, new = _overlap(objs, mine)
    return has_verb(said) and new >= 3 and new > known


def _antecedent_before(head: str, mine: set[str]) -> bool:
    """Live, 18 Dec: "make an Excel sheet of sales ... save it in Documents and open it" joined the weather task
    before it, because of "it". A pronoun points back to the task only when nothing before it in the same words can
    be what it means: a request that first names a new thing with a verb ("make an Excel sheet") and then says "it"
    means that thing. ("open it", "and send that too", "also the last one" still go on.)"""
    if not has_verb(head):
        return False
    strong = objects(head) - WEAK
    return bool(strong - mine)


def has_verb(text: str) -> bool:
    return any(w in VERBS for w in re.findall(r"[a-z']+", (text or "").lower().replace("'", "")))


def _path_words(p: str) -> set[str]:
    name = os.path.basename(str(p).rstrip("/\\"))
    stem, dot, ext = name.rpartition(".")
    return words(stem if dot else name) | ({ext.lower()} if dot and ext else set())


def vocab(t) -> set[str]:
    """What a task is about: its goal and title, the user's words in it, and the names it listed, opened or changed."""
    out = words(getattr(t, "goal", "")) | words(getattr(t, "title", ""))
    for turn in getattr(t, "turns", ()) or ():
        out |= words(turn.get("user", ""))
    for p in [*getattr(t, "files", ()), *(getattr(t, "files_offered", None) or [])]:
        out |= _path_words(p)
    for lst in getattr(t, "lists", ()) or ():
        for p in lst.get("paths", ())[:200]:
            out |= _path_words(p)
    return out


def _idle(t, now: float) -> float:
    return now - float(getattr(t, "active_at", now) or now)


def decide(text: str, store, *, click: bool = False, present: bool = False, guide: bool = False,
           now: float | None = None) -> Decision:
    """The word rules. `store` is the tasks.Store (its active task and its recent ones, `others`)."""
    t0 = time.perf_counter()
    now = store.clock() if now is None else now
    active = store.active if store.active is not None and store.active.state == "active" else None
    if active is not None and _idle(active, now) > IDLE_S:
        active = None

    def out(action: str, rule: str, task=None, **kw) -> Decision:
        return Decision(action, rule, task.id if task is not None else "", ms=(time.perf_counter() - t0) * 1000, **kw)

    if present:
        return out("none", "present")
    if click:
        return out("continue", "click", active) if active is not None else out("new", "click:no_active")
    said = (text or "").strip()
    m = NEW_TASK.match(said)
    if m:
        return out("new", "words:new_task", forced=True, text=said[m.end():].strip())
    if guide and active is not None:
        return out("continue", "guide_active", active)
    if active is not None and _YES_NO.match(said) and store.pending:
        return out("continue", "answer", active)
    objs = objects(said)
    mine = vocab(active) if active is not None else set()
    best, best_n = None, 0
    for t in reversed(list(getattr(store, "others", ()) or ())):  # the most recent first
        if t.state != "active" and t.state != "paused" or _idle(t, now) > IDLE_S:
            continue
        n = _overlap(objs, vocab(t))[0]
        if n > best_n:
            best, best_n = t, n
    if best is not None and best_n > _overlap(objs, mine)[0] and (objs - WEAK) and _names_mostly(objs, best):
        return out("back", "words:names_earlier", best)
    if BACK.search(said):
        # "back to my desktop files", "the previous task": the recent task the words fit best (places and kinds
        # count here), else the most recent one.
        cands = [t for t in reversed(list(getattr(store, "others", ()) or ()))
                 if t.state in ("active", "paused") and _idle(t, now) <= IDLE_S]
        if cands:
            scored = max(cands, key=lambda t: len(objs & vocab(t)))
            pick = scored if objs & vocab(scored) else cands[0]
            return out("back", "words:back_to", pick)
    if active is None:
        just = store.just_ended() if hasattr(store, "just_ended") else None
        if just is not None and RESUME.match(said):
            return out("back", "words:resume", just[0])
        return out("new", "no_active")
    ref = REFERENCE.search(said)
    if ref and not _antecedent_before(said[:ref.start()], mine) and not _new_request(said, objs, mine):
        return out("continue", "words:reference", active)
    if len(said.split()) <= CLARIFY_WORDS and CLARIFY.match(said) and getattr(active, "turns", None):
        return out("continue", "words:clarify", active)
    known, new = _overlap(objs, mine)
    if known and known >= new:
        return out("continue", "words:same_object", active)  # mostly the things this task is about
    verb = has_verb(said)
    if objs and verb:
        return out("new", "words:new_object")
    if not objs and len(said.split()) <= 3:
        return out("continue", "words:short", active)
    return out("unclear", "unclear", active)


# ---------------------------------------------------------------- the light-model label
LABELS = ("continue", "new")
TIMEOUT_S = 2.0
SYSTEM = ("A desktop assistant is in the middle of a task for the user. Decide whether the user's next words carry "
          "on that task or start a different one. Answer with exactly one word: continue or new.")


def parse(text: str) -> str:
    t = re.findall(r"[a-z]+", (text or "").lower())
    return t[0] if t and t[0] in LABELS else ""


def label_prompt(text: str, title: str) -> str:
    return f"The task: {title[:200]}\nThe user's next words: {text.strip()[:300]}"


async def label(text: str, title: str) -> tuple[str, str]:
    """(label or "", outcome). Never raises; never longer than TIMEOUT_S; never sets a cooldown."""
    import asyncio
    import inspect

    if os.environ.get("OCULIZ_FAKE_BRAIN") == "1":
        return "", "no_model"
    from . import router_fallback

    async def ask() -> str:
        from ..clients import get_client

        picked = await router_fallback._light_model()
        if picked is None:
            return "none"
        tool, model = picked
        client = get_client(tool)
        extra = {"max_tokens": 8} if "max_tokens" in inspect.signature(client.complete).parameters else {}
        got = ""
        from . import debug_trace

        agen = client.complete(model=model, messages=[{"role": "user", "content": label_prompt(text, title)}],
                               system=SYSTEM, **extra).__aiter__()
        with debug_trace.stage("resolver"):  # PR I: this call's label in the debug trace
            try:
                async for chunk in agen:
                    got += chunk
                    if len(got) >= 64:
                        break
            finally:
                try:
                    await agen.aclose()
                except Exception:
                    pass
        return parse(got) or "junk"

    try:
        got = await asyncio.wait_for(ask(), timeout=TIMEOUT_S)
    except asyncio.TimeoutError:
        return "", "timeout"
    except Exception:
        return "", "error"
    if got == "none":
        return "", "no_model"
    if got == "junk":
        return "", "junk"
    return got, "label"


async def resolve(text: str, store, **kw) -> Decision:
    """The word rules, then the label when they can't decide."""
    d = decide(text, store, **kw)
    if d.action != "unclear":
        return d
    active = store.active
    got, outcome = await label(text, getattr(active, "title", "") or getattr(active, "goal", ""))
    if got == "continue" and active is not None:
        return Decision("continue", "model:label", active.id, label=got, outcome=outcome, ms=d.ms)
    return Decision("new", "model:label" if got else "model:none", label=got, outcome=outcome, ms=d.ms)
