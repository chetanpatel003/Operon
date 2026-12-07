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
}
ALIASES = {
    "you tube": "youtube", "google mail": "gmail", "drive": "google drive", "docs": "google docs",
    "calendar": "google calendar", "maps": "google maps", "chat gpt": "chatgpt", "twitter": "x",
    "whatsapp": "whatsapp web", "spotify": "spotify web", "git hub": "github", "linked in": "linkedin",
}

_OPEN = re.compile(
    r"^\W*(?:(?:hey|ok(?:ay)?|please|oculiz|(?:can|could|would|will) you)\W+)*"
    r"(?:open(?: up)?|go to|launch|take me to)\s+(?P<target>.+?)"
    r"(?:\s+(?:please|for me|now|in (?:my|the) browser))*\W*$", re.I)
_DOMAIN = re.compile(r"^(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?:[/?#]\S*)?$", re.I)


def open_command(text: str) -> tuple[str, str] | None:
    """(name to say, URL) for "open youtube", "please open gmail", "go to
    example.com"; None for anything else, including apps and files."""
    m = _OPEN.match(text or "")
    if not m:
        return None
    target = re.sub(r"^(?:the|my)\s+", "", m.group("target").strip().lower())
    target = re.sub(r"\s+(?:website|site|page|web ?site)$", "", target)
    key = ALIASES.get(target, target)
    if key in SITES:
        return SITES[key]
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
