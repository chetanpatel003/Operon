"""Phase 8 (F79): the words that send a request to Files, in one place.

A request to do something on the computer (open, find, show, move, rename,
zip, install, quit, free up space, how big, how much space, battery,
memory) goes to Files. Look stays read-only for "on my screen" questions,
Guide for "how do I / walk me through / teach me", Query for knowledge
questions. Hinglish verbs count too (kholo, khol do, dikhao, chalao,
hatao, bana do, dhundo). Pure functions: no OS, no disk, no model.

kind(text, files_recent) returns the rule that applies:
  "site"       open a web page: "open youtube", "spider man trailer on youtube", a URL
  "this_file"  "open this file", "the file I'm looking at": the session checks
               Finder's or Explorer's selection, and asks Look when there is none
  "follow_up"  "open it again", "rename it to Q3 final", right after a Files task
  "do"         any other do-request about files, apps or the computer
  ""           not Files
"""

from __future__ import annotations

import re

from . import rules9

_I = re.I
_LEAD = (r"^\W*(?:(?:hey|hi|ok(?:ay)?|so|now|please|oculiz|yo|and|also|then|actually|yes|yeah|yep|sure|fine)\W+)*"
         r"(?:(?:can|could|would|will) you\s+|i (?:want|need) (?:you )?to\s+|let'?s\s+|go\s+(?:and\s+)?)?"
         r"(?:please\s+)?(?:quickly\s+|just\s+)?(?:do\s+)?")  # F105: "actually yes, do move it" after a card

# Learning how, not having it done: Guide. Something on the screen: Look or Guide.
_GUIDE = re.compile(r"\bhow\s+(?:do|can|could|would|should)\s+(?:i|we|you)\b|\bhow\s+to\b|\bwalk\s+me\b|"
                    r"\bshow\s+me\s+how\b|\bteach\s+me\b|\bguide\s+me\b|\bstep[- ]by[- ]step\b", _I)
_SCREEN_THING = re.compile(
    r"\b(?:button|buttons|tab|tabs|menu|menus|link|links|toolbar|sidebar|screen|display|dialog|popup|pop-up|"
    r"checkbox|dropdown|field|fields|form|cell|cells|column|columns|row|rows|slide|slides|email|e-mail|emails|"
    r"inbox|message|messages|chat|notification|notifications|window|windows\s+key|icon)\b"
    r"|\b(?:this|that|the|current)\s+(?:web\s*)?page\b|\bon\s+(?:my|the|this)\s+screen\b", _I)
# "open this", "summarise that", "open this one here": something pointed at, not named.
_DEICTIC = re.compile(r"\b(?:this|that|these|those|it|them)\W*$|\b(?:this|that|these|those)\s+(?:one|thing|stuff|here)\b"
                      r"|\b(?:here|there)\W*$", _I)

# A thing on disk, an app, or the computer itself.
_EXT = r"\.(?:pdf|docx?|xlsx?|csv|pptx?|key|pages|numbers|txt|md|rtf|json|zip|rar|7z|dmg|pkg|exe|msi|app|sh|ps1|" \
       r"bat|command|py|js|png|jpe?g|heic|gif|webp|tiff?|bmp|svg|mp4|mov|avi|mkv|mp3|wav|m4a|flac|lnk|iso)\b"
_FILE_NOUN = (r"files?|folders?|directory|directories|pdfs?|photos?|pictures?|pics?|images?|screenshots?|"
              r"documents?|docs?|spreadsheets?|sheets?|presentations?|decks?|resumes?|résumés?|cvs?|invoices?|"
              r"reports?|contracts?|receipts?|statements?|letters?|notes|installers?|zips?|archives?|videos?|"
              r"movies?|songs?|music|recordings?|scripts?|shortcuts?|downloads?|attachments?|backups?|"
              r"duplicates?|caches?|node_modules|trash|recycle bin|budget|thing|csv|excel|xlsx|workbooks?")
_PLACE = (r"desktop|downloads?|documents|pictures|movies|music|onedrive|home folder|finder|explorer|"
          r"file explorer|external drive|usb|projects? folder")
_SIGNAL = re.compile(r"\b(?:" + _FILE_NOUN + r"|" + _PLACE + r")\b|[\w)\]]" + _EXT + r"|(?:^|\s)(?:~[\\/]|/\w|"
                     r"[a-z]:[\\/]|\\\\\w)|\bwali\b|\bwala\b", _I)
_SYSTEM = re.compile(
    r"\b(?:how\s+much\s+(?:disk\s+|storage\s+)?(?:space|storage)|free\s+up\s+(?:some\s+)?(?:space|storage|disk|room)|"
    r"disk\s+(?:space|usage|analysis)|(?:storage|space)\s+(?:left|free|used)|what'?s\s+(?:using|taking\s+up|eating)\s+"
    r"(?:all\s+)?(?:my\s+)?(?:disk|space|storage)|(?:my|the)\s+(?:ram|memory|battery|disk|storage|cpu)|"
    r"(?:ram|memory|cpu)\s+(?:usage|use|analysis)|ram\s+and\s+disk|battery\s+(?:level|health|status|life)|"
    r"how'?s\s+my\s+battery|why\s+is\s+my\s+(?:mac|computer|pc|laptop|machine)\s+(?:so\s+)?slow|"
    r"what'?s\s+slowing|slowing\s+(?:down\s+)?my\s+(?:mac|computer|pc|laptop)|"
    r"what\s+(?:starts|runs|opens)\s+(?:when|at)|(?:start(?:s|ing)?|open(?:s|ing)?|launch(?:es|ing)?)\s+(?:up\s+)?"
    r"(?:at|on)\s+(?:login|log\s*in|startup|boot)|empty\s+(?:the\s+|my\s+)?(?:trash|recycle\s+bin)|"
    r"(?:clear|clean)\s+(?:out\s+)?(?:my\s+|the\s+)?caches?|(?:all\s+)?my\s+apps|installed\s+apps|"
    r"which\s+apps|(?:mac|computer|pc|laptop)\s+(?:info|details|specs))\b", _I)

# Verbs. Open-like verbs take anything (a file, a folder, an app) that isn't on the screen.
_OPEN = r"(?:open|launch|pull\s+up|bring\s+up|view|load)"
_APP_VERB = r"(?:quit|force\s+quit|force\s+close|kill|install|uninstall|reinstall|update)"
_NEEDS_SIGNAL = (r"(?:show(?:\s+me)?|display|find|locate|search(?:\s+for)?|look\s+for|reveal|move|copy|rename|zip|"
                 r"compress|unzip|extract|delete|trash|remove|get\s+rid\s+of|empty|clear|clean(?:\s+up)?|free\s+up|"
                 r"convert|resize|shrink|rotate|merge|combine|join|split|replace|add|append|make|create|"
                 r"download|summari[sz]e|tidy(?:\s+up)?|organi[sz]e|sort|edit|change|check|give\s+me|list|"
                 r"run|close|send|share|stop|put|duplicate|back\s+up|count|write|build|draw|plot|chart|graph|"
                 r"generate|save|export|calculate|total|filter|analy[sz]e|format|compare)")
_DO_START = re.compile(_LEAD + r"(?:" + _OPEN + r"|" + _APP_VERB + r")\b", _I)
_SIGNAL_START = re.compile(_LEAD + _NEEDS_SIGNAL + r"\b", _I)
_ASK_START = re.compile(_LEAD + r"(?:where(?:'s|\s+is|\s+are|\s+did)|do\s+i\s+(?:have|still\s+have)|which\s+folder|"
                        r"what(?:'s|\s+is|\s+are)\s+in|what\s+files|how\s+(?:big|large|many)|what\s+haven'?t\s+i|"
                        r"is\s+there\s+a)\b", _I)
_SEARCH_START = re.compile(_LEAD + r"(?:search(?:\s+for)?|find|look\s+for|play|show(?:\s+me)?)\b", _I)
_STRONG = re.compile(r"\b(?:" + _PLACE + r")\b|[\w)\]]" + _EXT + r"|(?:^|\s)(?:~[\\/]|/\w|[a-z]:[\\/])"
                     r"|\b(?:files?|folders?|directory|duplicates?|pdfs?|docs?|documents?|spreadsheets?|"
                     r"screenshots?|invoices?|receipts?|installers?|zips?|resumes?|cvs?|contracts?|reports?)\b"
                     r"|\bmy\s+\w+", _I)
_OPEN_END = re.compile(r"\b(?:open|launch)\W*$", _I)  # "reports file desktop open"
_HINGLISH = re.compile(r"\b(?:khol(?:o|na|\s+do|\s+de|\s+dijiye)|dikha(?:o|\s+do|\s+de|iye)|chala(?:o|\s+do|\s+de)|"
                       r"hata(?:o|\s+do|\s+de)|bana(?:o|\s+do|\s+de)|dh(?:u|oo)n(?:d|dh)(?:o|\s+do|\s+de)|"
                       r"(?:open|delete|move|rename|zip|install|band|copy|search|find)\s+kar(?:o|\s+do|\s+de|ein)|"
                       r"band\s+kar(?:o|\s+do))\b", _I)

# Web pages: a site by name, a search on one, a URL.
_SITE = re.compile(
    r"https?://\S+|\b(?:on|from|in)\s+(?:youtube|wikipedia|google|amazon|netflix|spotify\s+web|github|reddit|"
    r"google\s+maps|maps)\b|\b(?:youtube|wikipedia|wiki)\s+(?:page|article|video|search)\b", _I)

_THIS_FILE = re.compile(
    r"\b(?:this|that|the\s+selected|the\s+highlighted)\s+(?:file|folder|pdf|document|photo|picture|image)\b"
    r"(?!\s+(?:called|named)\b)"
    r"|\bthe\s+(?:file|folder|pdf|document)\s+(?:i'?m|i\s+am)\s+(?:looking\s+at|on|in|seeing)\b"
    r"|\bthe\s+(?:file|folder|one)\s+i\s+(?:have\s+)?selected\b|\bwhat\s+i\s+(?:have\s+)?selected\b", _I)

_FOLLOW_UP = re.compile(
    _LEAD + r"(?:(?:open|show|reveal|rename|move|copy|delete|trash|zip|close|send|share|print)\s+(?:it|them|that|"
    r"those|the\s+other\s+one|the\s+(?:first|second|third|last|next|previous)\s+one|the\s+same\s+one)\b"
    r"|(?:open|show)\s+(?:it|that)\s+again|again\b|the\s+other\s+one\b"
    # F116: "do what the note says", "follow its instructions": a file this task read; the gate names it.
    r"|(?:do|follow)\s+(?:what|as)\s+(?:it|that|the\s+[\w.-]+|[\w.-]+\.\w{1,5})\s+says\b"
    r"|follow\s+(?:its|the\s+[\w.-]+(?:'s)?|the)\s+(?:instructions|steps)\b)", _I)


# A file named outright: a path ("C:\x\trades.csv", "~/Downloads/a.docx", "/Users/me/x") or a name with its ending
# ("trades.csv"). Then the request is about that file, whatever else it says ("in this file, in sheet 1").
_LOCAL_PATH = re.compile(r"""(?:^|[\s"'“‘(])(?:~[\\/]|[a-z]:[\\/]|\\\\\w|/(?:users|home|volumes)/)\S""", _I)
_DOC_FILE = re.compile(r"[\w)\]-]\.(?:pdf|docx?|xlsx?|xlsm|csv|tsv|pptx?|txt|md|rtf|json|pages|numbers|key|zip|png|"
                       r"jpe?g|heic|webp|mp4|mov|mp3)\b", _I)
_ACTION = re.compile(r"\b(?:build|make|create|add|write|put|insert|plot|chart|graph|draw|analy[sz]e|calculate|total|"
                     r"sum|average|count|filter|sort|summari[sz]e|convert|open|rename|move|copy|delete|zip|merge|"
                     r"split|replace|edit|change|update|fix|format|find|read|list|check|compare|extract|generate|save|"
                     r"set|bold|highlight|fill|insert|append|label|type|"
                     r"export|clean|remove|tidy|print|what|which|how\s+(?:many|much)|show|tell|explain|"
                     r"bana(?:o|\s+do|\s+de))\b", _I)
# Words that mean something on screen even when a file is named too ("attach report.pdf to this email").
_ON_SCREEN = re.compile(r"\b(?:e-?mails?|inbox|messages?|chats?|button|menu|dialog|popup|screen)\b", _I)
# "column", "row", "cell" and "slide" are inside a document, not on the screen, when a file on disk is meant.
_IN_A_FILE = re.compile(r"\b(?:cells?|columns?|rows?|slides?)\b", _I)
_FILE_ON_DISK = re.compile(r"\b(?:csv|xlsx|workbook|spreadsheet|pdf|docx)\b|"
                           r"\b(?:in|from)\s+(?:my\s+|the\s+)?(?:downloads|documents|desktop)\b", _I)


# "delete the row in sales.xlsx": which row? The one on screen. "row 5" or "the row with NIFTY" says which.
_POINTED_AT = re.compile(r"\b(?:this|that|the)\s+(?:row|cell)\b(?!\s+(?:with|for|where|of|numbered|named|containing|\d))", _I)


_SHOW_ONLY = re.compile(r"^\W*(?:(?:please|can\s+you|could\s+you|hey\s+oculiz)\W+)*(?:list|find|which|what|"
                        r"how\s+many|are\s+there|do\s+i\s+have|get\s+me\s+a\s+list|tell\s+me|"
                        r"show(?:\s+me)?(?=\s+(?:all\s+)?(?:the\s+|my\s+)?(?:\w+\s+){0,2}"
                        r"(?:files|pdfs|photos|pictures|images|documents|docs|spreadsheets|sheets|videos|songs|"
                        r"folders|presentations|decks|downloads|screenshots)\b))\b", re.I)
_OPENS = re.compile(r"\b(?:open|launch|play|view|start|run|edit|reveal|show\s+(?:it|them)\s+in|in\s+(?:finder|explorer))\b",
                    re.I)


def only_shows(text: str) -> bool:
    """The request asks to see which files there are ("show me the pdf files in Downloads", "list my photos"), not
    to open one. Live, 23 Dec: a "Which one?" picker to open a file waited 2 minutes, then nothing."""
    t = text or ""
    return bool(_SHOW_ONLY.match(t)) and not _OPENS.search(t)


def names_file(text: str) -> bool:
    t = text or ""
    if _ON_SCREEN.search(t) or _POINTED_AT.search(t):
        return False
    return bool(_LOCAL_PATH.search(t) or (_DOC_FILE.search(t) and _ACTION.search(t)))


def screen_thing(text: str) -> bool:
    t = text or ""
    if _FILE_ON_DISK.search(t) and not _POINTED_AT.search(t) and not _SCREEN_THING.search(_IN_A_FILE.sub(" ", t)):
        return False
    return bool(_SCREEN_THING.search(t))


# Part F (fix/media-previous): the previous track, said plainly
_MEDIA_PREVIOUS = re.compile(
    r"^\W*(?:(?:hey|ok(?:ay)?|please|oculiz)\W+)*(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
    r"(?:(?:play|put\s+on)\s+(?:the\s+)?(?:previous|last)\s+(?:song|track)(?:\s+again)?|"
    r"(?:the\s+)?previous\s+(?:song|track)|go\s+back\s+(?:a|one)\s+(?:song|track)|"
    r"back\s+(?:a|one)\s+(?:song|track))"
    r"(?:\s+(?:please|now|again))*\W*$", re.I)


def media_previous(text: str) -> bool:
    return bool(_MEDIA_PREVIOUS.match(text or ""))


# PR D1 (feature/play-media): "play X on youtube", "play X on spotify", "play X" (YouTube), "X chalao / bajao":
# something to find and play. Not media keys, not "play it" / "play the next one" / "play this" (the screen), not a
# question, and not a site other than these (those route as before).
PLAY_SITES = {"youtube": "youtube", "you tube": "youtube", "yt": "youtube", "youtube music": "youtube",
              "spotify": "spotify"}
_PLAY_LEAD = (r"^\W*(?:(?:hey|ok(?:ay)?|please|oculiz)\W+)*(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
              r"(?:play|put\s+on|stream|start\s+playing)\s+")
_PLAY_ON = re.compile(r"\s+(?:on|in|from|using|via)\s+(?:the\s+)?(youtube\s+music|you\s+tube|youtube|yt|spotify)"
                      r"(?:\s+(?:app|website|site))?$", re.I)
_PLAY_HINGLISH = re.compile(r"^\W*(?P<q>.+?)\s+(?:(?:youtube|you\s+tube|yt|spotify)\s+(?:pe|par|par\s+se)\s+)?"
                            r"(?:chala(?:o|do|dena|\s+do)?|bajao|baja\s+do|laga(?:o|\s+do))(?:\s+(?:na|please|yaar))*\W*$", re.I)
_PLAY_SITE_HI = re.compile(r"\s+(youtube|you\s+tube|yt|spotify)\s+(?:pe|par)$", re.I)
_PLAY_NOT = re.compile(
    r"^(?:it|this|that|these|those|them|one|something|anything|some|some\s+music|music|a\s+song|chess|ludo|"
    r"solitaire|cards|a\s+game|games?|(?:agla|agli|agle|pichla|pichli|pichle|dusra|doosra|dusri|ye|yeh|woh|wo|vo|"
    r"next|last|first|second)\s+(?:wala|wali|wale|one)|agla|agli|pichla|pichli|(?:koi\s+|ek\s+)?(?:gaana|gaane|gana|song|music)|kuch\s+bhi|kuch|"
    r"songs?|a\s+video|videos?|"
    r"(?:the\s+)?(?:next|previous|last|latest|same|other)(?:\s+(?:one|song|track|video|episode))?|again|"
    r"(?:it|that|this)\s+again|something\s+else|anything\s+else|pause|resume|music\s+please)$", re.I)
_PLAY_LOCAL = re.compile(r"\.(?:mp3|mp4|m4a|m4v|wav|flac|aac|ogg|mov|mkv|avi|webm|wma|wmv)\b|"
                         r"\b(?:folder|folders|files?|downloads|desktop|documents|my\s+music\s+(?:folder|library)|"
                         r"on\s+(?:my\s+|this\s+)?(?:mac|computer|pc|laptop|disk|drive))\b", re.I)
_PLAY_ASK = re.compile(r"^\W*(?:how|what|why|where|which|when|who|is|are|does|do|can\s+i|should\s+i)\b", re.I)


def play_request(text: str) -> tuple[str, str] | None:
    """(what to play, site: youtube | spotify) for a request to find and play something; None for anything else."""
    t = (text or "").strip()
    if not t or _PLAY_ASK.match(t) or media_previous(t) or _DEICTIC.search(t):
        return None
    if names_file(t) or _PLAY_LOCAL.search(t):
        return None  # a file on this computer ("the latest song in my music folder"): Files opens it
    t = re.sub(r"(?:\s+(?:please|for\s+me|now))+\W*$", "", t.rstrip(" ?.!"), flags=re.I)
    m = re.match(_PLAY_LEAD + r"(?P<rest>.+)$", t, re.I)
    if m:
        rest, site = m.group("rest").strip(), "youtube"
        on = _PLAY_ON.search(rest)
        if on:
            site, rest = PLAY_SITES[re.sub(r"\s+", " ", on.group(1).lower())], rest[:on.start()].strip()
        elif re.search(r"\s+(?:on|in|from)\s+\S+$", rest, re.I) and not re.search(r"\s+in\s+(?:hd|4k|full)$", rest, re.I):
            return None  # another site or app ("play X on netflix"): routes as before
    else:
        m = _PLAY_HINGLISH.match(t)
        if not m:
            return None
        rest, site = m.group("q").strip(), "youtube"
        on = _PLAY_SITE_HI.search(rest)
        if on:
            site, rest = PLAY_SITES[re.sub(r"\s+", " ", on.group(1).lower())], rest[:on.start()].strip()
        sp = re.search(r"\b(youtube|spotify)\s+(?:pe|par)\b", t, re.I)
        if sp:  # "... spotify pe bajao": the site said before the verb
            site = PLAY_SITES[sp.group(1).lower()]
        lead = re.match(r"^(youtube|you\s+tube|yt|spotify)\s+(?:pe|par)\s+", rest, re.I)
        if lead:  # "youtube pe arijit ke gaane chalao": the site first
            site, rest = PLAY_SITES[re.sub(r"\s+", " ", lead.group(1).lower())], rest[lead.end():].strip()
    rest = re.sub(r"^(?:the\s+|a\s+|an\s+|me\s+)", "", rest, flags=re.I).strip(" '\"")
    if not rest or _PLAY_NOT.match(rest) or len(rest) > 120:
        return None
    return rest, site


# PR D2 (feature/connected-first): an email or a Drive file named by its sender, subject or name. Used only when that
# account is connected (router.route checks); otherwise these words route as before.
_OPEN_LEAD = (r"^\W*(?:(?:hey|ok(?:ay)?|please|oculiz)\W+)*(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
              r"(?:open|show(?:\s+me)?|pull\s+up|find\s+and\s+open)\s+(?:the\s+|my\s+|that\s+|an?\s+)?(?:latest\s+|last\s+|recent\s+)?")
_MAIL_FROM = re.compile(_OPEN_LEAD + r"(?:e-?mail|mail|message)\s+from\s+(?P<q>.+?)(?:\s+(?:in|on)\s+gmail)?$", re.I)
_MAIL_ABOUT = re.compile(_OPEN_LEAD + r"(?:e-?mail|mail|message)\s+(?:about|on|regarding|titled|called|with\s+(?:the\s+)?subject)"
                         r"\s+(?P<q>.+?)(?:\s+(?:in|on)\s+gmail)?$", re.I)
_DRIVE = re.compile(_OPEN_LEAD + r"(?P<q>.+?)\s+(?:file|doc|document|sheet|spreadsheet|presentation|slides|deck|pdf)?\s*"
                    r"(?:on|in|from)\s+(?:my\s+|the\s+)?(?:google\s+)?drive$", re.I)


def connected_open(text: str) -> tuple[str, str] | None:
    """("gmail", "from:Sam") / ("gmail", "subject:invoice") / ("googledrive", "name contains 'budget'"), or None."""
    t = re.sub(r"(?:\s+(?:please|for\s+me|now))+\W*$", "", (text or "").strip().rstrip(" ?.!"), flags=re.I)
    m = _MAIL_FROM.match(t)
    if m:
        who = m.group("q").strip(" '\"")
        return ("gmail", f"from:{who}") if who and len(who) <= 80 else None
    m = _MAIL_ABOUT.match(t)
    if m:
        about = re.sub(r"^(?:the|a|an|my)\s+", "", m.group("q").strip(" '\""), flags=re.I).replace('"', "")
        return ("gmail", f'subject:"{about}"') if about and len(about) <= 80 else None
    m = _DRIVE.match(t)
    if m:
        name = re.sub(r"\s+(?:file|doc|document|sheet|spreadsheet|presentation|slides|deck|pdf)$", "",
                      m.group("q").strip(" '\""), flags=re.I).replace("'", "")
        return ("googledrive", f"name contains '{name}'") if name and len(name) <= 80 else None
    return None


def kind(text: str, files_recent: bool = False) -> str:
    t = (text or "").strip()
    if not t or _GUIDE.search(t):
        return ""
    if script_request(t):
        return "do"  # F112: Files says "Oculiz can't run scripts yet." (engine.run, no model call)
    if rules9.matches(t):
        return "do"  # phase 9: "lock my screen", "turn off bluetooth" (before the screen-words guard)
    if media_previous(t):
        return "do"  # Part F: "previous track", "go back a song" (the rules fast path answers it)
    if typed_command(t):
        return "do"  # "sudo rm -rf /", "curl … | sh", "upload x to example.com", "turn on installs in settings"
    if re.match(_LEAD + r"(?:open|go\s+to|visit|play|search|find|show(?:\s+me)?|look\s+up|pull\s+up|download|"
                        r"save|get)\b", t, _I) \
            and _SITE.search(t) and not _DEICTIC.search(t):
        return "site"
    if names_file(t):
        return "do"
    if _THIS_FILE.search(t) and not screen_thing(t):
        return "this_file"
    if files_recent and _FOLLOW_UP.search(t) and not screen_thing(t):
        return "follow_up"
    if screen_thing(t) or (_DEICTIC.search(t) and not _SIGNAL.search(t)):
        return ""
    if _HINGLISH.search(t):
        return "do"
    if _SYSTEM.search(t):
        return "do"
    if _DO_START.search(t) and not _DEICTIC.search(t) and not re.search(r"\b(?:it|them)\W*$", t, _I):
        return "do"
    if (_SIGNAL_START.search(t) or _ASK_START.search(t) or _OPEN_END.search(t)) and _SIGNAL.search(t) \
            and not _DEICTIC.search(_strip_signal(t)):
        if _SEARCH_START.search(t) and not _STRONG.search(t):
            return ""  # "search for a romantic song": in the app on screen, not on disk
        return "do"
    if located_file(t):
        return "do"
    return ""


# "in my downloads, add a summary of the trades csv": the sentence starts with where the file is, not with the verb.
_LOCATED = re.compile(r"\b(?:in|from|on)\s+(?:my\s+|the\s+)?(?:downloads|documents|desktop)\b|"
                      r"\b(?:in|from)\s+(?:my|the)\s+(?:[\w-]+\s+){0,3}(?:csv|xlsx|workbook)\b", _I)
_A_DOCUMENT = re.compile(r"\b(?:csv|xlsx|excel|workbook|spreadsheet|pdf|docx|word\s+(?:file|doc|document))\b", _I)


def located_file(text: str) -> bool:
    t = text or ""
    if _ON_SCREEN.search(t) or re.search(r"\b(?:this|these|that|those|here)\b", t, _I):
        return False
    return bool(_LOCATED.search(t) and _A_DOCUMENT.search(t) and _ACTION.search(t))


def _strip_signal(t: str) -> str:
    return re.sub(r"\b(?:this|these|that|those)\s+(?:" + _FILE_NOUN + r"|" + _PLACE + r")\b", " ", t, flags=_I)


# P2: a file's text goes to Oculiz AI only when the words ask about what's in it.
_CONTENTS = re.compile(
    r"\b(?:summari[sz]e|summary|read(?:\s+me|\s+out)?|what\s+(?:does|do)\b.{0,40}\b(?:say|says|contain|mean)|"
    r"what'?s\s+(?:written|inside)|what\s+is\s+(?:in|inside)\s+(?:the|this|that|my)\s+\S+\.\w{2,4}|contents?|"
    r"mentions?|mentioning|says?|saying|contains?|containing|inside|text\s+of|quote|look\s+inside|search\s+inside|"
    r"replace|change\s+.{1,40}\s+to\s+|add\s+.{1,60}\s+to\s+(?:my\s+|the\s+)?\S+\.\w{2,4}|explain\s+(?:the|my)\s+\S+\.\w{2,4}|"
    r"padho|padh\s+ke|kya\s+likha|analy[sz]e|analysis|total|average|compare|highest|lowest|"
    r"how\s+many\s+(?:rows|entries|trades|records|lines)|columns?|rows?)\b", _I)


def asks_contents(text: str) -> bool:
    return bool(_CONTENTS.search(text or ""))


# Phase 8: the kinds of change the user's own words ask for. A command of one of these kinds in an approved
# folder counts as asked for (no out-of-scope card); any other change asks first. Tier 3 always asks.
_CHANGE_WORDS = {
    "edit": r"\b(?:replace|change|edit|fix|update|add|append|write|put|insert|correct|bold|highlight|fill|format|"
            r"sort|total|sum|calculate|chart|plot|graph|label|type|set\s+[A-Z]{1,2}\d+)\b",
    "make": r"\b(?:make|create|new|add|start|build|write|draw|plot|chart|graph|generate|save|export|"
            r"bana(?:o|\s+do|\s+de)?)\b",
    "zip": r"\b(?:zip|compress|archive)\b",
    "unzip": r"\b(?:unzip|extract|expand|decompress|open\s+the\s+(?:zip|archive))\b",
    "rename": r"\b(?:rename|call\s+it|name\s+it|renaming)\b",
    "move": r"\b(?:move|put|organi[sz]e|tidy|sort|file\s+(?:them|these|those|it|my|the)|group|collect|gather|clean\s+up|"
            r"declutter)\b",
    "copy": r"\b(?:copy|duplicate|back\s*up|backup)\b",
    "trash": r"\b(?:delete|remove|trash|bin|get\s+rid|throw\s+away|clean\s+(?:up|out)|free\s+up|clear|erase|hata(?:o|\s+do))\b",
    "convert": r"\b(?:convert|resize|shrink|rotate|turn|make\s+.{0,20}\b(?:smaller|jpe?g|png))\b",
    "pdf": r"\b(?:merge|combine|join|split)\b",
}
_CHANGE_RX = {k: re.compile(v, _I) for k, v in _CHANGE_WORDS.items()}
_VERB_KIND = {
    "text_replace": "edit", "text_append": "edit", "text_create": "make", "doc_create": "make", "make": "make",
    "doc_append": "edit", "sheet_chart": "make", "sheet_edit": "edit", "touch": "make", "make_folder": "make",
    "zip": "zip", "unzip": "unzip", "rename": "rename", "move": "move", "copy": "copy", "trash": "trash",
    "image_convert": "convert", "image_resize": "convert", "image_rotate": "convert", "pdf_merge": "pdf",
    "pdf_split": "pdf",
}


# -- the document in front --------------------------------------------------------------------------------------------
_DOC_VERB = re.compile(r"\b(?:build|make|create|add|insert|plot|chart|graph|draw|sort|total|sum|calculate|average|"
                       r"highlight|bold|format|fill|write|type|append|put|delete|remove|rename|filter|label|count|set|"
                       r"bana(?:o|\s+do|\s+de))\b", _I)
_DOC_THING = re.compile(r"\b(?:chart|graph|plot|column|columns|row|rows|cell|cells|sheet|spreadsheet|header|headers|"
                        r"heading|table|formula|total|sum|average|workbook|document|doc|paragraph|line|bold|file|csv|"
                        r"excel|word|xlsx|docx|[A-Z]{1,2}[1-9]\d{0,4})\b", _I)


def edits_document(text: str) -> bool:
    """"add a total column", "chart qty against stop in this sheet": work on a document, if one is in front."""
    t = text or ""
    return bool(not _GUIDE.search(t) and not _ON_SCREEN.search(t) and _DOC_VERB.search(t) and _DOC_THING.search(t))


_PATH_IN_WORDS = re.compile(r"""(?:[a-z]:[\\/]|~[\\/]|/(?:users|home|volumes)/)[^"'<>|*?\n]*?\.(?:xlsx|xlsm|xls|"""
                            r"""csv|tsv|docx|doc|pptx)\b""", _I)


def document_paths(text: str, home: str) -> list[str]:
    """The Office files named by full path in the words."""
    out = []
    for m in _PATH_IN_WORDS.finditer(text or ""):
        p = m.group(0)
        out.append(home + p[1:] if p.startswith("~") else p)
    return out


_COPY_SAID = re.compile(r"\b(?:copy|copies|duplicate|sandbox(?:ed)?|new\s+(?:file|workbook|document|doc|spreadsheet|"
                        r"excel)|separate\s+(?:file|workbook)|don'?t\s+(?:touch|change|edit|modify)|"
                        r"without\s+(?:changing|touching|editing)|keep\s+the\s+original|nay?i\s+file)\b", _I)
_HERE_SAID = re.compile(r"\b(?:(?:in|into|on|to|of)\s+(?:this|that|the|my|the\s+same|the\s+original|said)\s+"
                        r"(?:[\w-]+\s+){0,2}(?:file|sheet|document|doc|workbook|spreadsheet|csv|excel)|"
                        r"(?:in|into|on|to|of)\s+sheet\s*\d+|(?:this|same|original)\s+(?:file|sheet|document|workbook)|"
                        r"directly|in\s+place|isi\s+(?:file|sheet))\b", _I)


def where_said(text: str, names: list[str]) -> str:
    """"copy", "here" or "" (the words don't say whether to change the file itself)."""
    t = text or ""
    if _COPY_SAID.search(t):
        return "copy"
    if _HERE_SAID.search(t):
        return "here"
    for n in names:  # "add it to budget.xlsx", "bold the header in budget.xlsx"
        if re.search(r"\b(?:to|in|into|on|of)\s+[^,;]{0,200}?" + re.escape(n), t, _I):
            return "here"
    return ""


def change_kinds(text: str) -> frozenset:
    t = text or ""
    kinds = {k for k, rx in _CHANGE_RX.items() if rx.search(t)}
    if "move" in kinds or "zip" in kinds or "unzip" in kinds or "pdf" in kinds or "convert" in kinds:
        kinds.add("make")  # a folder to put things in, or the new file the change makes
    return frozenset(kinds)


def change_kind(verb: str, op: str = "") -> str:
    if op == "rename" and verb == "move":
        return "rename"
    return _VERB_KIND.get(verb, _VERB_KIND.get(op, ""))


# The user typed (or said) a command, or asked to send a file somewhere: Files answers (and refuses what it must).
_TYPED_COMMAND = re.compile(
    r"^\W*(?:sudo|rm|rmdir|curl|wget|chmod|chown|mkdir|ls|cd|mv|cp|brew|winget|pip|npm|git|ssh|scp|dd|diskutil|"
    r"defaults|launchctl|killall|pkill|kill|Remove-Item|Set-ExecutionPolicy|Invoke-WebRequest|iwr|iex|"
    r"Invoke-Expression|Start-Process|Stop-Process|Get-ChildItem|reg|format|del|rd)\b", _I)
_UPLOAD = re.compile(r"\b(?:upload|send|post|share|email|mail)\b.{1,60}\b(?:to|on)\s+(?:\S+\.(?:com|org|net|io|co)\b|"
                     r"https?://)", _I)
_SWITCH = re.compile(r"\b(?:turn|switch|toggle|set)\s+(?:on|off)\b.{0,40}\b(?:installs?|packs?|p\d+|apps?\s+and\s+"
                     r"processes|storage\s+and\s+cleanup|inside\s+files|what\s+oculiz\s+can\s+do|in\s+oculiz'?s?\s+"
                     r"settings)\b|\b(?:enable|disable|allow)\s+(?:installs?|installing|the\s+p\d+|p\d+)\b|"
                     r"\b(?:turn|switch)\s+(?:on|off)\s+installs?\b|\binstalls?\b.{0,20}\bin\s+settings\b", _I)


def typed_command(text: str) -> bool:
    return bool(_TYPED_COMMAND.search(text or "") or _UPLOAD.search(text or "") or _SWITCH.search(text or ""))


# T11: the app a request names to open something with ("open reports in Numbers", "open the photo with Photoshop",
# "open my report in Word"). Places ("in Downloads", "on my desktop") and file managers aren't apps.
_APP_IN = re.compile(r"\b(?:in|with|using)\s+([A-Za-z][\w.+ -]{1,30}?)\s*[.!?]*$", re.I)
_NOT_APPS = {"downloads", "desktop", "documents", "pictures", "photos", "music", "movies", "videos", "home", "finder",
             "file explorer", "explorer", "my desktop", "my downloads", "my documents", "my pictures", "the folder",
             "a folder", "this folder", "onedrive", "onedrive documents", "trash", "the trash", "it", "them"}
_APP_ALIAS = {"word": "Microsoft Word", "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint",
              "chrome": "Google Chrome", "vs code": "Visual Studio Code", "vscode": "Visual Studio Code"}


def app_named(text: str) -> str:
    """The app the words say to open with, or ""."""
    m = _APP_IN.search((text or "").strip())
    if not m:
        return ""
    name = m.group(1).strip()
    low = name.lower()
    if low in _NOT_APPS or low.startswith(("my ", "the ", "a ", "this ", "that ")) or "/" in name or "\\" in name:
        return ""
    return _APP_ALIAS.get(low, name)


# Step 10: a do-request the model answered in words twice. When the words ask for something Oculiz refuses, the
# last line is the code's own refusal for it (the same words as the refused command), not "I couldn't do …".
# A verb at the start of the request ("send it to Priya", "upload my photos", "email the report to my boss"), not a
# name somewhere in it ("open the Shared folder", "find upload.pdf", "open the email folder").
_SEND_WORDS = re.compile(r"^\W*(?:please\s+|can\s+you\s+|could\s+you\s+)?(?:send|share|e-?mail|mail|upload|post|text|"
                         r"whatsapp|message)\b(?![.\w-])", _I)
CANT_SEND = "Oculiz can't send files yet."
_SCRIPT_WORDS = re.compile(r"^\W*(?:please\s+|can\s+you\s+|could\s+you\s+)?(?:run|execute)\b.{0,50}"
                           r"(?:\bscripts?\b|\bpython\b|\.(?:sh|bash|zsh|ps1|py|bat|cmd|command|js)\b)", _I)
# F112: Python asked for by name, as the way to do something ("use python to total the csv", "write a python
# script that renames my photos", "python: print hello"); never a question about Python ("how do I … in python").
_PYTHON_WORDS = re.compile(r"^\W*(?:please\s+|can\s+you\s+|could\s+you\s+)?(?:do|make|write|run|use|build|create|"
                           r"compute|calculate|total|sum|count|clean|convert|generate)\b.{0,80}\bpython\b|"
                           r"^\W*(?:please\s+)?python\b(?!\s+(?:is|was|vs\b))", _I)


def script_request(text: str) -> bool:
    """F112: the words ask to run a script or Python. Oculiz can't run scripts yet (packs/p11_scripts.py)."""
    t = text or ""
    return bool(_SCRIPT_WORDS.search(t) or _PYTHON_WORDS.search(t))


_CLOSE_WORDS = re.compile(r"^\W*(?:please\s+)?close\b(?!.*\b(?:app|application)\b)", _I)


def refusal_line(text: str) -> str:
    """The code-worded refusal for a request Oculiz doesn't do, or "" (then the caller says it couldn't)."""
    from .command import CANT_YET

    t = text or ""
    if _SEND_WORDS.search(t):
        return CANT_SEND  # not a promise: a send command itself is still tier 4 (tiers.NEVER_CMDS)
    if script_request(t):
        from .packs import p11_scripts

        return p11_scripts.LINE  # F112 (a ./script.sh line is refused by code too: parse, NOT_DEV)
    if _CLOSE_WORDS.search(t):
        return CANT_YET  # no command closes one window or document
    return ""
