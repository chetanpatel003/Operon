"""The task's scope for Check (UIX-A step 2): which sites, apps and typed values are the user's.

Built from the user's own words at task start. It grows only by the user's yes (a card or an answer to `ask`); nothing a
page, a screen or the model wrote ever adds to it (the F117 rule). Immutable: every `with_*` returns a new scope.

- domains: the sites the request names (a URL, a host, a known site such as "youtube") plus the page the task starts on.
  A site is its registrable domain ("mail.google.com" and "google.com" are one site).
- approved_domains: sites the user said yes to on a card. At most `max_domains` sites in all (types.TaskLimits).
- values: text the user may have typed: in their request, or confirmed (an `ask` answer, a confirmed card).
- profile_fields: the saved-profile fields approved on the plan card, for this task (UIX-C writes
  `{profile:email}`; code swaps the value in at typing time).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

from ...same_name import words as name_words
from .. import sites

MAX_DOMAINS = 3

# UIX-R R10: a URL whose host is an IPv4 address or localhost counts too (http://127.0.0.1:7852/login.html: the host
# 127.0.0.1, not "login.html" from its path); a bare name still needs letters at the end (example.com).
_HOST = re.compile(r"(?<![@\w.-])((?:https?://(?:\d{1,3}(?:\.\d{1,3}){3}|localhost)(?::\d+)?(?:[/?#][^\s\"'<>]*)?)|"
                   r"(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?::\d+)?(?:[/?#][^\s\"'<>]*)?)",
                   re.I)
_PROFILE = re.compile(r"^\{profile:([a-z_]+)\}$")
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac", "edu"}

# Words in the request that make a task one that commits (a send, a purchase, a booking, a delete). They don't allow
# anything by themselves: a commit still gets a card. They make an unlabelled button count as one.
_COMMIT_WORDS = {
    "send": r"send|e-?mail|reply|forward|post|publish|share|message|submit|apply",
    "pay": r"pay|buy|purchase|order|checkout|check out|book|reserve|subscribe|donate|tip",
    "delete": r"delete|remove|cancel|unsubscribe|close my account|erase",
}
_SAVE_WORDS = re.compile(r"\b(?:save|update|change|edit|rename|apply|overwrite|set|store|remember|add to my)\b", re.I)
# The words ask to send or share a file, a picture or a screenshot: attaching it is part of the job, and the Send press
# is the one that asks (the user, 20 Dec: "Attach" asked twice before the Send card in "send the screenshot to Chetan")
_SHARE_WORDS = re.compile(r"\b(?:send|share|attach|upload|forward|e-?mail|message|whats?app\s+(?:it|this|that))\b", re.I)


def site_of(url_or_host: str) -> str:
    """The registrable domain of a URL or host, lower case, "" when there is none."""
    s = (url_or_host or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "//" + s
    try:
        host = (urlsplit(s).hostname or "").lower().strip(".")
    except ValueError:
        return ""
    if not host or "." not in host:
        return host  # localhost, an intranet name
    if re.fullmatch(r"[\d.]+", host):
        return host
    labels = host.split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _fold(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").casefold()).strip()


def said(value: str, text: str) -> bool:
    """The user's words hold `value`, as seen() finds it, and by whole words in every script too: a vowel sign is part
    of its word, so "राम" is not in "रामा" (bug 142). An invisible mark between words stays a gap, as in seen()."""
    if not seen(value, text):
        return False
    v, t = (name_words("".join(" " if unicodedata.category(c) == "Cf" else c for c in s)) for s in (value, text))
    return "".join(v).isascii() or any(t[i:i + len(v)] == v for i in range(len(t)))


def seen(value: str, text: str) -> bool:
    """`value` appears in `text` as whole words (casefolded, spaces collapsed): "1" is not in "20th". The wider reading,
    for where a match makes Oculiz ask (words that came from the page); what the user said is said()."""
    v, t = _fold(value), _fold(text)
    if not v:
        return False
    tail = r"(?:st|nd|rd|th)?(?![\w])" if v.isdigit() else r"(?![\w])"  # "20" is in "the 20th"
    return re.search(r"(?<![\w])" + re.escape(v) + tail, t) is not None


def _edits(a: str, b: str, most: int) -> int:
    """Damerau-Levenshtein distance (a swap of two letters is one edit), or most + 1 once it is larger."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > most:
            return most + 1
        prev2, prev = prev, cur
    return prev[-1]


def app_said(app: str, text: str) -> bool:
    """The user's words name this app: as written (said), or typed with a slip. Every word of the app's name of 4
    letters or more has a word in the text with the same first letter within 1 edit (2 for 7 letters or more); shorter
    words must be exact. Live, 19 Dec: "opne the calcultor" asked 'Open the app "Calculator"? That app isn't one you
    asked for.' Shared by the engine (named) and the scope gate (names_app), so both read the words the same way."""
    if said(app, text):
        return True
    names = name_words(_fold(app))
    typed = name_words(_fold(text))
    if not names or not typed:
        return False
    for n in names:
        if len(n) < 4:
            if n not in typed:
                return False
            continue
        most = 2 if len(n) >= 7 else 1
        if not any(w[0] == n[0] and len(w) >= 3 and _edits(w, n, most) <= most for w in typed):
            return False
    return True


def host_of(url_or_host: str) -> str:
    """The full host of a URL or host, lower case ("" when there is none)."""
    s = (url_or_host or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "//" + s
    try:
        return (urlsplit(s).hostname or "").lower().strip(".")
    except ValueError:
        return ""


def request_hosts(request: str) -> frozenset[str]:
    """Z3 (UIX-Z): the hosts the user's words name: a host as written, or a known site's whole registrable domain."""
    out: set[str] = set()
    for m in _HOST.finditer(request or ""):
        h = host_of(m.group(1))
        if h:
            out.add(h)
    for key in sites.named_in(_fold(request)):  # a known site by any of its names, with its family's addresses
        out.update(h for h in (host_of(d) for d in (*sites.domains_of(key), *sites.family_of(key))) if h)
    return frozenset(out)


def request_family(request: str) -> frozenset[str]:
    """The official other addresses of the known sites the words name (sites.FAMILY: "google doc" names docs.new). They
    are the same product, so they are allowed and never count toward MAX_DOMAINS."""
    out: set[str] = set()
    for key in sites.named_in(_fold(request)):
        out.update(d for d in (site_of(h) for h in sites.family_of(key)) if d)
    return frozenset(out)


def request_domains(request: str) -> frozenset[str]:
    out: set[str] = set()
    for m in _HOST.finditer(request or ""):
        d = site_of(m.group(1))
        if d:
            out.add(d)
    for key in sites.named_in(_fold(request)):
        out.update(d for d in (site_of(h) for h in sites.domains_of(key)) if d)
    return frozenset(out)


@dataclass(frozen=True)
class TaskScope:
    request: str = ""
    domains: frozenset = frozenset()
    approved_domains: frozenset = frozenset()
    apps: frozenset = frozenset()
    commits: frozenset = frozenset()  # "send", "pay", "delete": what the user's words ask to do
    saves: bool = False  # the words ask to save, update or change something (F118)
    shares: bool = False  # the words ask to send or share something: attaching a file to it isn't asked about
    profile_fields: frozenset = frozenset()
    confirmed_values: tuple = field(default=(), hash=False)
    max_domains: int = MAX_DOMAINS
    family: frozenset = frozenset()  # a named site's official other addresses: allowed, never counted (request_family)
    # Z3 (UIX-Z): the hosts that are the user's (named, approved on a card, or the page the task starts on). A host
    # under one of them (shop.example.com under example.com) or its www twin is theirs; a sibling on the same
    # registrable domain (elsewhere.example.com next to shop.example.com) is not, and asks. The limit counts sites.
    hosts: frozenset = frozenset()
    kinds: frozenset = frozenset()  # commits.py's kinds the engine's quick check found in the request (bug 123)

    # -- what is the user's ---------------------------------------------------------------------------------
    @property
    def all_domains(self) -> frozenset:
        return self.domains | self.approved_domains

    def has_site(self, url_or_host: str) -> bool:
        return site_of(url_or_host) in self.all_domains or site_of(url_or_host) in self.family

    def has_host(self, url_or_host: str) -> bool:
        """The host is one the user named, approved or started on, a host under one of those, its www twin, or the
        root of its registrable domain (example.com or www.example.com from flights.example.com). A sibling
        (elsewhere.example.com) is not."""
        h = host_of(url_or_host)
        if not h:
            return False
        for mine in self.hosts:
            root = site_of(mine)
            if h == mine or h.endswith("." + mine) or mine == "www." + h or h == "www." + mine \
                    or h == root or h == "www." + root:
                return True
        return False

    def user_said(self, value: str) -> bool:
        """The user's own words or a value they confirmed (never page text, never the model's)."""
        return said(value, self.request) or any(_fold(value) == _fold(c) for c in self.confirmed_values)

    def value_is_users(self, value: str, field_hint: str = "") -> bool:
        """Check's typed-value rule: the user's own words or a confirmed value (user_said), or (F256, the driver's
        D2) wholly a date on the same calendar day as a date in those words. `field_hint`: the field's own name and
        value, read only for a shown date format (DD/MM/YYYY) to settle an ambiguous day and month."""
        from . import dates

        if self.user_said(value):
            return True
        words = " ".join((self.request, *self.confirmed_values))
        return dates.same_day(value, words, field_hint)

    def profile_field(self, text: str) -> str:
        """The field name when `text` is exactly `{profile:name}`, else ""."""
        m = _PROFILE.match(text or "")
        return m.group(1) if m else ""

    def names_app(self, app: str) -> bool:
        return bool(app) and (_fold(app) in self.apps or app_said(app, self.request))

    def room_for(self, url_or_host: str, visited: frozenset = frozenset()) -> bool:
        """A new site fits under the limit (sites used so far this task, plus the new one)."""
        return len((set(self.all_domains) | set(visited) | {site_of(url_or_host)}) - set(self.family)) <= self.max_domains

    # -- growing it: only by the user's yes ------------------------------------------------------------------
    def with_site(self, url_or_host: str) -> "TaskScope":
        d, h = site_of(url_or_host), host_of(url_or_host)
        if not d or (d not in self.all_domains and len(self.all_domains) >= self.max_domains):
            return self
        return replace(self, approved_domains=self.approved_domains | {d}, hosts=self.hosts | ({h} if h else set()))

    def with_start_page(self, url_or_host: str) -> "TaskScope":
        """The page the task begins on is the user's own context (they were looking at it)."""
        d, h = site_of(url_or_host), host_of(url_or_host)
        if not d or (d not in self.all_domains and len(self.all_domains) >= self.max_domains):
            return self
        return replace(self, domains=self.domains | {d}, hosts=self.hosts | ({h} if h else set()))

    def with_value(self, value: str) -> "TaskScope":
        v = (value or "").strip()
        return self if not v else replace(self, confirmed_values=self.confirmed_values + (v,))

    def with_profile_fields(self, fields) -> "TaskScope":
        return replace(self, profile_fields=self.profile_fields | frozenset(fields))


def build(request: str, *, profile_fields=(), start_page: str = "", apps=()) -> TaskScope:
    """The scope from the user's words. `apps`: app names the user named (desktop lane); `start_page`: the URL or
    app the user was on."""
    req = request or ""
    # the user's words, not an address in them ("httpbin.org/forms/post" is no "post", live 23 Dec)
    words = re.sub(r"\S*[./]\S*[./]\S*|\S+\.(?:com|org|net|in|io|co|ai|app|dev)\b\S*", " ", req, flags=re.I)
    commits = frozenset(k for k, pat in _COMMIT_WORDS.items() if re.search(r"\b(?:" + pat + r")\b", words, re.I))
    domains = set(request_domains(req))
    sc = TaskScope(request=req, domains=frozenset(sorted(domains)[:MAX_DOMAINS]),
                   apps=frozenset(_fold(a) for a in apps), commits=commits,
                   saves=bool(_SAVE_WORDS.search(req)), shares=bool(_SHARE_WORDS.search(req)),
                   profile_fields=frozenset(profile_fields), hosts=request_hosts(req), family=request_family(req))
    return sc.with_start_page(start_page) if start_page else sc
