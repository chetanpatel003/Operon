"""Known sites for "open <site>" (F27): the open_site shortcut opens them
straight away, with no model and no screenshot. Anything that isn't a known
site or a bare domain ("open finder", "open my invoice") isn't handled here
and routes as usual."""

from __future__ import annotations

import re

# name -> (what Oculiz calls it, URL). Aliases point at the same entry.
SITES: dict[str, tuple[str, str]] = {
    "youtube": ("YouTube", "https://www.youtube.com"),
    "gmail": ("Gmail", "https://mail.google.com"),
    "google": ("Google", "https://www.google.com"),
    "google drive": ("Google Drive", "https://drive.google.com"),
    "google docs": ("Google Docs", "https://docs.google.com"),
    "google sheets": ("Google Sheets", "https://docs.google.com/spreadsheets"),
    "google slides": ("Google Slides", "https://docs.google.com/presentation"),
    "google forms": ("Google Forms", "https://docs.google.com/forms"),
    "google calendar": ("Google Calendar", "https://calendar.google.com"),
    "google maps": ("Google Maps", "https://maps.google.com"),
    "github": ("GitHub", "https://github.com"),
    "chatgpt": ("ChatGPT", "https://chatgpt.com"),
    "linkedin": ("LinkedIn", "https://www.linkedin.com"),
    "x": ("X", "https://x.com"),
    "whatsapp web": ("WhatsApp Web", "https://web.whatsapp.com"),
    "netflix": ("Netflix", "https://www.netflix.com"),
    "amazon": ("Amazon", "https://www.amazon.com"),
    "reddit": ("Reddit", "https://www.reddit.com"),
    "wikipedia": ("Wikipedia", "https://www.wikipedia.org"),
    "outlook": ("Outlook", "https://outlook.live.com"),
    "notion": ("Notion", "https://www.notion.so"),
    "figma": ("Figma", "https://www.figma.com"),
    "spotify web": ("Spotify", "https://open.spotify.com"),
    "irctc": ("IRCTC", "https://www.irctc.co.in"),  # F108: its sign-in is the LOGIN button on this page
}
# F108: "open github and log in": the sign-in page, where a site has its own. The user signs in there; Oculiz never
# types a password, a code or an account name.
SIGN_IN: dict[str, str] = {
    "github": "https://github.com/login",
    "linkedin": "https://www.linkedin.com/login",
    "reddit": "https://www.reddit.com/login",
    "netflix": "https://www.netflix.com/login",
    "notion": "https://www.notion.so/login",
    "figma": "https://www.figma.com/login",
    "gmail": "https://accounts.google.com/ServiceLogin?service=mail",
}
# Part F (fix/app-address): apps whose web version is a site above ("Spotify isn't installed here, so I opened it on
# the web"), and the app addresses that have a web equivalent. Any other app address (a custom scheme) can start a
# program, so it is refused.
APP_WEB = {"spotify": "spotify web"}
_SPOTIFY_KINDS = ("search", "track", "album", "artist", "playlist", "show", "episode")
_SCHEME = re.compile(r"^([a-z][a-z0-9+.-]+):(.*)$", re.I)  # two letters at least: one letter is a drive (C:)


# Jarvis (17 Dec 2026): a service's website -> its desktop app's name (apps.find_app finds Store apps too). With the
# app installed, the engine opens the app, not the site, unless the user's words ask for the browser.
WEB_APP = {
    "open.spotify.com": "Spotify", "spotify.com": "Spotify", "web.whatsapp.com": "WhatsApp", "whatsapp.com": "WhatsApp",
    "app.slack.com": "Slack", "slack.com": "Slack", "notion.so": "Notion", "notion.com": "Notion",
    "teams.microsoft.com": "Microsoft Teams", "teams.live.com": "Microsoft Teams", "discord.com": "Discord",
    "web.telegram.org": "Telegram", "zoom.us": "Zoom", "app.zoom.us": "Zoom", "figma.com": "Figma",
    "music.apple.com": "Apple Music", "music.amazon.in": "Amazon Music", "music.amazon.com": "Amazon Music",
    "open.jiosaavn.com": "JioSaavn", "jiosaavn.com": "JioSaavn", "wynk.in": "Wynk Music",
}
_WANTS_WEB = re.compile(r"\b(?:browser|website|web\s*(?:site|player|version|app)?|chrome|edge|firefox|brave|online)\b"
                        r"|\.(?:com|in|org|net|so|us)\b", re.I)


_DO_IN = re.compile(r"^(?:send|message|text|tell|ping|dm|reply|write|post|search|find|check|read|show|call|open|start|make|create|set|"
                    r"mute|join)\b.*?\b(?:on|in|using|via|through|from)\s+(?:my\s+|the\s+)?(?P<a>[\w ]{2,20}?)(?:\s+(?:app|web))?(?:\s*(?:,|\band\b|"
                    r"\bsaying\b|\bthat\b|\bto\b|:).*)?$|^(?P<b>whatsapp)\s+\S", re.I)


def service_named(words: str) -> tuple[str, str] | None:
    """(the app's name, its website) when the words ask to do something in a service that has both ("send a hi to
    Chetan on WhatsApp"); None for a question about it, and when the words ask for the browser."""
    s = " ".join(re.sub(r"^\W*(?:(?:hey|ok|okay|oculiz|please|can you|could you)\W+)+", "", words or "", flags=re.I).split()).strip(" .!")
    m = _DO_IN.match(s)
    if not m or s.endswith("?") or re.match(r"^(?:tell|show)\s+me\b", s, re.I) or _WANTS_WEB.search(s):
        return None
    said = (m.group("a") or m.group("b") or "").lower().strip()
    names = {n.lower(): n for n in WEB_APP.values()} | {"teams": "Microsoft Teams"}
    name = names.get(said)
    if name is None or name == "Spotify":  # Spotify is worked in the background (platform/spotify.py)
        return None
    return name, "https://" + next(h for h, n in WEB_APP.items() if n == name)


def app_for_web(url: str, words: str = "") -> tuple[str, str] | None:
    """(the app's name, the address to open in it) for a service's web page, or None: no such app, or the user's
    words ask for the browser. The address is an app address when the app has one for that page (Spotify's
    spotify:<kind>:<id> and spotify:search:<words>), else "" (open the app itself; only for the site's home page)."""
    from urllib.parse import unquote, urlsplit

    if words and _WANTS_WEB.search(words):
        return None
    u = urlsplit(url or "")
    host = (u.hostname or "").lower().removeprefix("www.")
    name = WEB_APP.get(host)
    if not name:
        return None
    path = (u.path or "").strip("/")
    if name == "Spotify":
        parts = path.split("/")
        if len(parts) >= 2 and parts[0].lower() == "search":
            return name, "spotify:search:" + "/".join(parts[1:])
        if len(parts) >= 2 and parts[0].lower() in _SPOTIFY_KINDS:
            return name, f"spotify:{parts[0].lower()}:{unquote(parts[1])}"
    return (name, "") if not path else None


def web_for_app(app: str) -> tuple[str, str] | None:
    """(name, URL) of an app's web version, or None."""
    key = re.sub(r"\.(?:app|exe)$", "", (app or "").strip(), flags=re.I).lower()
    site = APP_WEB.get(key)
    return SITES[site] if site else None


def app_address(text: str) -> tuple[str, str | None] | None:
    """An app address (scheme:rest, not http/https, not a drive): (scheme, its https page or None). None when it
    isn't one."""
    m = _SCHEME.match((text or "").strip())
    if not m or m.group(1).lower() in ("http", "https", "file"):
        return None
    scheme, rest = m.group(1).lower(), m.group(2)
    if scheme == "spotify":
        from urllib.parse import quote

        parts = rest.split(":")
        for i in range(len(parts) - 2, -1, -1):  # the last kind:value pair (spotify:user:x:playlist:ID)
            if parts[i].lower() in _SPOTIFY_KINDS:
                kind, value = parts[i].lower(), ":".join(parts[i + 1:])
                if kind == "search":
                    return scheme, f"https://open.spotify.com/search/{quote(value)}"
                return scheme, f"https://open.spotify.com/{kind}/{quote(value, safe='')}"
        return scheme, "https://open.spotify.com" if not rest.strip(":") else None
    return scheme, None


# A known site's own other addresses: the same product, so naming it names them too. Live, 19 Dec: "open a new google
# doc and type ..." planned https://docs.new (Google's own address for a new document) and was asked "docs.new isn't a
# site you asked for". Only a product's official addresses belong here.
FAMILY: dict[str, tuple[str, ...]] = {
    "google docs": ("docs.new",),
    "google sheets": ("sheets.new",),
    "google slides": ("slides.new",),
    "google forms": ("forms.new",),
    "google calendar": ("cal.new",),
    "youtube": ("youtu.be",),
    "x": ("twitter.com",),
}


def names_of(key: str) -> tuple[str, ...]:
    """The ways the user names a known site for the safety scope: its key and its aliases of more than one word ("you
    tube", "linked in"). One-word aliases ("docs", "drive", "maps") are everyday words: "open my docs" is a folder."""
    return (key, *[a for a, k in ALIASES.items() if k == key and " " in a])


def named_in(text: str) -> list[str]:
    """The known sites the words name, by name or alias, one or many of it ("google doc", "google docs"): their keys."""
    low = " ".join((text or "").lower().split())
    out = []
    for key in SITES:
        for name in names_of(key):
            stem = name[:-1] if name.endswith("s") and len(name) > 4 else name
            if len(stem) >= 3 and re.search(r"(?<![\w])" + re.escape(stem) + r"s?(?![\w])", low):
                out.append(key)
                break
    return out


def domains_of(key: str) -> tuple[str, ...]:
    """A known site's own host."""
    from urllib.parse import urlsplit

    return (urlsplit(SITES[key][1]).hostname or "",)


def family_of(key: str) -> tuple[str, ...]:
    """A known site's other official addresses (FAMILY)."""
    return FAMILY.get(key, ())


SIGN_IN_LINE = "Sign in there yourself: I never type passwords, codes or account details."
ALIASES = {
    "you tube": "youtube", "google mail": "gmail", "drive": "google drive", "docs": "google docs",
    "calendar": "google calendar", "maps": "google maps", "chat gpt": "chatgpt", "twitter": "x",
    "whatsapp": "whatsapp web", "git hub": "github", "linked in": "linkedin",
}

_OPEN = re.compile(
    r"^\W*(?:(?:hey|ok(?:ay)?|please|oculiz|(?:can|could|would|will) you)\W+)*"
    r"(?:open(?: up)?|go to|launch|take me to)\s+(?P<target>.+?)"
    r"(?:\s+(?:please|for me|now|in (?:my|the) browser))*\W*$", re.I)
# F108: "open my irctc and log in with my account", "go to github and sign in": the site, then a sign-in clause.
_SIGN_IN = re.compile(r"\s*(?:,|\band\b|\bthen\b|&)\s*(?:please\s+)?(?:log\s*(?:me\s+)?in(?:to)?|login|sign\s*(?:me\s+)?in(?:to)?)"
                      r"\b.*$", re.I)
_DOMAIN = re.compile(r"^(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?:[/?#]\S*)?$", re.I)


def wants_sign_in(text: str) -> bool:
    """F108: the words ask to sign in to the site they open ("... and log in with my account")."""
    return bool(_SIGN_IN.search(text or ""))


def open_command(text: str) -> tuple[str, str] | None:
    """(name to say, URL) for "open youtube", "please open gmail", "go to
    example.com"; None for anything else, including apps and files. "... and log in" (F108) gives the site's
    sign-in page where it has one (the user signs in; nothing is typed)."""
    t = text or ""
    login = wants_sign_in(t)
    if login:
        t = _SIGN_IN.sub("", t)
    m = _OPEN.match(t)
    if not m:
        return None
    target = re.sub(r"^(?:the|my)\s+", "", m.group("target").strip().lower())
    target = re.sub(r"\s+(?:account|website|site|page|web ?site|app)$", "", target)
    key = ALIASES.get(target, target)
    if key in SITES:
        name, url = SITES[key]
        return name, (SIGN_IN.get(key, url) if login else url)
    if _DOMAIN.match(target) and " " not in target:
        url = target if re.match(r"^https?://", target) else f"https://{target}"
        return re.sub(r"^https?://(?:www\.)?", "", url).split("/")[0], url
    return None


def name_for(url: str) -> str:
    """What Oculiz calls a known site's page ("YouTube"), or its host without "www." ("" for none)."""
    m = re.match(r"^https?://([^/?#:]+)", url or "", re.I)
    if not m:
        return ""
    host = m.group(1).lower()
    for name, u in SITES.values():
        if re.match(r"^https?://([^/?#:]+)", u).group(1).lower() == host:
            return name
    return re.sub(r"^www\.", "", host)
