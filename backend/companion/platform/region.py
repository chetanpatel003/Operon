"""The country the user's computer is set to, so shopping, travel and prices use their own sites and money (live,
23 Dec: "find Sapiens on amazon" went to amazon.com in dollars for a user in India). Read once from the OS:
Windows' Region setting (GetUserGeoID), macOS's locale (AppleLocale). Never sent anywhere but the planner's prompt."""

from __future__ import annotations

import ctypes
import re
import sys
from functools import lru_cache

_NAMES = {
    "IN": "India", "US": "the United States", "GB": "the United Kingdom", "AE": "the United Arab Emirates",
    "CA": "Canada", "AU": "Australia", "DE": "Germany", "FR": "France", "JP": "Japan", "SG": "Singapore",
    "SA": "Saudi Arabia", "NG": "Nigeria", "KE": "Kenya", "ZA": "South Africa", "BR": "Brazil", "MX": "Mexico",
    "ID": "Indonesia", "PK": "Pakistan", "BD": "Bangladesh", "PH": "the Philippines", "NL": "the Netherlands",
    "ES": "Spain", "IT": "Italy", "NZ": "New Zealand", "IE": "Ireland",
}


def _windows() -> str:
    k = ctypes.windll.kernel32
    geo = k.GetUserGeoID(16)  # GEOCLASS_NATION
    buf = ctypes.create_unicode_buffer(8)
    if geo and k.GetGeoInfoW(geo, 4, buf, 8, 0):  # GEO_ISO2
        return buf.value
    return ""


def _mac() -> str:
    from . import proc

    out = proc.run(["/usr/bin/defaults", "read", "-g", "AppleLocale"], timeout=2).stdout.strip()  # "en_IN", "en_GB@..."
    m = re.search(r"_([A-Z]{2})\b", out)
    return m.group(1) if m else ""


@lru_cache(maxsize=1)
def code() -> str:
    """ISO 3166 two-letter code, upper case; "" when it can't be read."""
    try:
        c = _windows() if sys.platform == "win32" else _mac() if sys.platform == "darwin" else ""
    except Exception:
        c = ""
    return c.upper() if re.fullmatch(r"[A-Za-z]{2}", c or "") else ""


def line() -> str:
    """The planner's line, or "" when the country is unknown."""
    c = code()
    if not c:
        return ""
    name = _NAMES.get(c, c)
    return (f"THE USER IS IN {name.upper()} ({c}): for shopping, travel, food, prices and services use that country's "
            "sites, currency and units (its own Amazon, its local stores) unless the user names another site or country.")
