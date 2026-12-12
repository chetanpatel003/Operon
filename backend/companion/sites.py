"""Known sites for "open <site>" (F27): the open_site shortcut opens them
straight away, with no model and no screenshot. Anything that isn't a known
site or a bare domain ("open finder", "open my invoice") isn't handled here
and routes as usual."""

from __future__ import annotations

import re
from urllib.parse import quote

# name -> (what Oculiz calls it, URL). Aliases point at the same entry.
SITES: dict[str, tuple[str, str]] = {
    "youtube": ("YouTube", "https://www.youtube.com"),
    "gmail": ("Gmail", "https://mail.google.com"),
    "google": ("Google", "https://www.google.com"),
    "google drive": ("Google Drive", "https://drive.google.com"),
    "google docs": ("Google Docs", "https://docs.google.com"),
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
    "prime video": ("Prime Video", "https://www.primevideo.com"),
    "hotstar": ("JioHotstar", "https://www.hotstar.com"),
    "sony liv": ("Sony LIV", "https://www.sonyliv.com"),
    "skyscanner": ("Skyscanner", "https://www.skyscanner.co.in"),
    "flipkart": ("Flipkart", "https://www.flipkart.com"),
    "myntra": ("Myntra", "https://www.myntra.com"),
    "snapdeal": ("Snapdeal", "https://www.snapdeal.com"),
    "blinkit": ("Blinkit", "https://blinkit.com"),
    "swiggy": ("Swiggy", "https://www.swiggy.com"),
    "zomato": ("Zomato", "https://www.zomato.com"),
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
SIGN_IN_LINE = "Sign in there yourself: I never type passwords, codes or account details."
ALIASES = {
    "you tube": "youtube", "google mail": "gmail", "drive": "google drive", "docs": "google docs",
    "calendar": "google calendar", "maps": "google maps", "chat gpt": "chatgpt", "twitter": "x",
    "amazon prime": "prime video", "amazon prime video": "prime video", "jiohotstar": "hotstar",
    "jio hotstar": "hotstar", "sonyliv": "sony liv",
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
    target = re.sub(r"\s+(?:account|website|site|page|web ?site|app|link)$", "", target)
    key = ALIASES.get(target, target)
    if key in SITES:
        name, url = SITES[key]
        return name, (SIGN_IN.get(key, url) if login else url)
    if _DOMAIN.match(target) and " " not in target:
        url = target if re.match(r"^https?://", target) else f"https://{target}"
        return re.sub(r"^https?://(?:www\.)?", "", url).split("/")[0], url
    return None


# An app's own address ("spotify:search:F1 theme") is not a program and not a web page. Oculiz opens apps by name and web
# pages by https address, so an app address is turned into the page that does the same thing, when there is one. Only
# these are known; any other kind of address is not opened (a custom scheme can start anything).
def _spotify(rest: str) -> str:
    kind, _, what = rest.partition(":")
    if kind == "search" and what.strip():
        return "https://open.spotify.com/search/" + quote(what.strip(), safe="")
    if kind in ("track", "album", "artist", "playlist", "show", "episode") and re.fullmatch(r"[A-Za-z0-9]{10,40}", what):
        return f"https://open.spotify.com/{kind}/{what}"
    return "https://open.spotify.com" if not rest.strip() else ""


_APP_ADDRESSES = {"spotify": _spotify}


def from_uri(text: str) -> str:
    """The web page for an app's own address, or "" when the text isn't one or has no web equivalent."""
    m = re.match(r"^([a-z][a-z0-9+.-]*):(.*)$", (text or "").strip(), re.I | re.S)
    if not m or re.match(r"^[a-z]$", m.group(1), re.I):  # a drive letter is a path
        return ""
    fn = _APP_ADDRESSES.get(m.group(1).lower())
    return fn(m.group(2)) if fn else ""


def is_address(text: str) -> bool:
    """Looks like an address ("scheme:rest"), not a program's name or a drive path ("C:\\x")."""
    return bool(re.match(r"^[a-z][a-z0-9+.-]+:\S", (text or "").strip(), re.I))


def web_equivalent(name: str) -> tuple[str, str] | None:
    """(name, URL) of the web version of an app by name ("Netflix" -> its site), for an app that isn't installed. None
    when the name isn't a known site: Oculiz then says it isn't installed."""
    key = re.sub(r"\.(?:app|exe)$", "", (name or "").strip().lower())
    key = ALIASES.get(key, key)
    return SITES.get(key) or SITES.get(key + " web")  # "spotify" -> "spotify web"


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
