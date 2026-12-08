"""Phase 9: the fact lines for packs P5 and up, from what each executor
reported (facts.py calls line()). Code's words only."""

from __future__ import annotations

import datetime

from . import fmt

_ADMIN = "I can't check that without an administrator."


def _battery_health(o: dict, os_name: str) -> str:
    if o.get("none"):
        return "I couldn't find a battery here."
    parts = [f"Battery {o['percent']}%" if o.get("percent") is not None else "Battery"]
    if o.get("cycles") is not None:
        parts.append(fmt.plural(o["cycles"], "charge cycle"))
    if o.get("condition"):
        parts.append(f"condition {o['condition']}")
    if o.get("capacity") is not None:
        parts.append(f"holds {o['capacity']}% of its original capacity")
    return ", ".join(parts) + "."


def _os_status(o: dict, os_name: str) -> str:
    days, rest = divmod(o["up_s"], 86400)
    up = fmt.plural(days, "day") if days else fmt.plural(rest // 3600, "hour") if rest >= 3600 \
        else fmt.plural(max(1, rest // 60), "minute")
    return f"{o['os']}, running for {up} since the last restart."


def _updates(o: dict, os_name: str) -> str:
    if os_name == "win":
        apps = f"{fmt.plural(o['apps'], 'app')} {'has an update' if o['apps'] == 1 else 'have updates'}." \
            if o.get("apps") else "Your apps are up to date."
        checked = f" Windows last checked for updates on {o['checked']}." if o.get("checked") else ""
        return apps + checked + (" Installing system updates needs an administrator, so I can't; ask me to open "
                                 "Windows Update.")
    n = o.get("count", 0)
    if not n:
        return "No system updates are waiting."
    return (f"{fmt.plural(n, 'system update')} {'is' if n == 1 else 'are'} waiting: {', '.join(o['names'])}. "
            "Installing them needs an administrator, so I can't; ask me to open Software Update.")


def _backup_status(o: dict, os_name: str) -> str:
    what = "File History" if os_name == "win" else "Time Machine"
    if not o.get("configured"):
        return f"{what} isn't set up."
    if os_name == "win":
        return "File History is set up. I couldn't read when it last ran."
    if o.get("running"):
        pct = f" ({o['percent']}%)" if o.get("percent") is not None else ""
        return f"Time Machine is backing up now{pct}."
    if not o.get("when"):
        return "Time Machine has a backup disk, but I couldn't read when it last finished."
    when = datetime.datetime(*o["when"])
    return f"Time Machine last backed up on {when.day} {when:%B} at {when:%H:%M}."


def _encryption(o: dict, os_name: str) -> str:
    what = "BitLocker" if os_name == "win" else "FileVault"
    if o.get("on") is None:
        return _ADMIN
    return f"{what} is on: your disk is encrypted." if o["on"] else f"{what} is off: your disk isn't encrypted."


def _firewall(o: dict, os_name: str) -> str:
    if o.get("on") is None:
        return "I couldn't check the firewall."
    return "The firewall is on." if o["on"] else "The firewall is off. Turning it on needs an administrator."


def _devices(o: dict, os_name: str) -> str:
    found = f"Connected: {', '.join(o['devices'])}." if o.get("devices") else "I don't see anything plugged in or paired."
    return found + (f" Drives: {', '.join(o['drives'])}." if o.get("drives") else "")


def _network(o: dict, os_name: str) -> str:
    if o.get("hidden"):
        wifi = "On Wi-Fi (macOS hides its name from me)"
    elif o.get("ssid"):
        wifi = f"Wi-Fi {o['ssid']}"
    else:
        wifi = "I don't see a Wi-Fi network"
    signal = f", signal {o['signal']}" if o.get("signal") else ""
    ip = f" This computer's address on your network is {o['ip']}." if o.get("ip") else " It has no network address."
    return f"{wifi}{signal}.{ip}"


def _internet_check(o: dict, os_name: str) -> str:
    if not o.get("ok"):
        return "The internet isn't answering."
    if o.get("replies") is None:
        return "The internet is working."
    ms = f", {o['ms']} ms" if o.get("ms") is not None else ""
    return f"The internet is working ({o['replies']} of 3 replies{ms})."


def _speed_test(o: dict, os_name: str) -> str:
    if o.get("unsupported"):
        return "Windows has no built-in speed test. Ask me to open a speed-test site."
    up = f", upload {o['up']} Mbps" if o.get("up") is not None else ""
    return f"Download {o['down']} Mbps{up}."


def _virus_scan(o: dict, os_name: str) -> str:
    if o.get("found"):
        return "Quick scan finished and found something. Open Windows Security to see it and deal with it."
    return "Quick scan finished: no threats found."


def _suspicious(o: dict, os_name: str) -> str:
    if not o.get("total"):
        return "I didn't find installers, scripts or disk images there."
    rows = ", ".join(f"{i['name'][:60]} ({i['kind']}, {'from ' + i['from'] if i['from'] else 'source unknown'})"
                     for i in o["items"])
    more = f" and {o['total'] - len(o['items'])} more" if o["total"] > len(o["items"]) else ""
    return f"{fmt.plural(o['total'], 'thing')} to look at: {rows}{more}. I didn't open any of them."


_LINES = {
    "virus_scan": _virus_scan, "suspicious": _suspicious,
    "battery_health": _battery_health, "os_status": _os_status, "updates": _updates,
    "backup_status": _backup_status, "encryption": _encryption, "firewall": _firewall, "devices": _devices,
    "network": _network, "internet_check": _internet_check, "speed_test": _speed_test,
    "update_page": lambda o, w: f"Opened {'Windows' if w == 'win' else 'Software'} Update.",
    "speed_site": lambda o, w: "Opened a speed-test site.",
}


HEALTH = ("battery_health", "os_status", "updates", "update_page", "backup_status", "encryption", "firewall",
          "devices", "network", "internet_check", "speed_test", "speed_site")


def health_ops() -> tuple[str, ...]:
    return HEALTH


def handles(verb: str) -> bool:
    return verb in _LINES


def line(verb: str, out: dict, os_name: str) -> str:
    return _LINES[verb](out or {}, os_name)
