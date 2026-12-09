"""P5: reads about the computer's health. Each function returns only the few
fields its fact line needs: serial numbers, hardware and volume ids, network
hardware addresses and Wi-Fi passwords are never kept. Output that can't be
read is "I couldn't check that", never a guess."""

from __future__ import annotations

import json
import os
import plistlib
import re
import tempfile

from ... import testclock
from . import proc
from .files import FilesError

PING_HOST = "1.1.1.1"  # always this one: a host named in a command is never contacted
SPEED_SITE = "https://fast.com"
UPDATE_PAGE = {"mac": "x-apple.systempreferences:com.apple.Software-Update-Settings.extension",
               "win": "ms-settings:windowsupdate"}


def _unreadable() -> FilesError:
    return FilesError("failed", "I couldn't check that.")


def _out(name: str, *args: str, os_name: str = "mac", timeout: float = 20, ok: bool = True) -> str:
    from ..terminal import programs

    r = proc.run([programs.path(name, win=os_name == "win"), *args], timeout=timeout)
    if ok and r.returncode != 0:
        raise _unreadable()
    return r.stdout


def _find(pattern: str, text: str) -> str:
    m = re.search(pattern, text)
    return m.group(1).strip() if m else ""


# -- battery -----------------------------------------------------------------------------------------------------------
def _charge() -> dict | None:
    from .system import battery

    return battery()


def battery_health(os_name: str = "mac") -> dict:
    charge = _charge()
    out = {"percent": (charge or {}).get("percent"), "cycles": None, "condition": "", "capacity": None}
    if os_name == "win":
        with tempfile.TemporaryDirectory() as d:  # deleted with the report in it
            path = os.path.join(d, "battery.xml")
            _out("powercfg", "/batteryreport", "/xml", "/output", path, os_name="win", timeout=40, ok=False)
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    xml = f.read(2_000_000)
            except OSError:
                xml = ""
        design = _find(r"<DesignCapacity>(\d+)<", xml)
        full = _find(r"<FullChargeCapacity>(\d+)<", xml)
        cycles = _find(r"<CycleCount>(\d+)<", xml)
        out["cycles"] = int(cycles) if cycles else None
        out["capacity"] = round(100 * int(full) / int(design)) if full and design and int(design) else None
    else:
        text = _out("system_profiler", "SPPowerDataType", ok=False)
        cycles = _find(r"Cycle Count:\s*(\d+)", text)
        capacity = _find(r"Maximum Capacity:\s*(\d+)%", text)
        out["cycles"] = int(cycles) if cycles else None
        out["capacity"] = int(capacity) if capacity else None
        out["condition"] = _find(r"Condition:\s*([A-Za-z ]{2,30})", text)
    if out["percent"] is None and out["cycles"] is None and out["capacity"] is None:
        out["none"] = True
    return out


# -- the system and its updates ----------------------------------------------------------------------------------------
def _boot_time() -> float:
    import psutil

    return psutil.boot_time()


def os_status(os_name: str = "mac") -> dict:
    from .system import system_info

    return {"os": system_info()["os"], "up_s": max(0, int(testclock.now() - _boot_time()))}


def _win_update_dates() -> tuple[str, str]:
    """(last time Windows looked for updates, last time it installed some), as dates, "" when unknown."""
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        results = proc.com_object("Microsoft.Update.AutoUpdate", dynamic=True).Results
        return tuple(str(x)[:10] if x else "" for x in (results.LastSearchSuccessDate,
                                                        results.LastInstallationSuccessDate))
    except Exception:  # noqa: BLE001
        return "", ""


def updates(os_name: str = "mac") -> dict:
    if os_name == "win":
        text = _out("winget", "upgrade", "--disable-interactivity", "--accept-source-agreements", os_name="win",
                    timeout=50, ok=False)
        n = _find(r"(\d+)\s+upgrades?\s+available", text)
        checked, _installed = _win_update_dates()
        if not n and not checked and "No installed package" not in text:
            raise _unreadable()
        return {"apps": int(n or 0), "checked": checked}
    from ..terminal import programs

    r = proc.run([programs.path("softwareupdate"), "-l"], timeout=50)
    text = f"{r.stdout}\n{r.stderr}"
    names = [m.strip() for m in re.findall(r"Title:\s*([^,\n]{1,60})", text)]
    if not names and "No new software available" not in text:
        raise _unreadable()
    return {"names": names[:6], "count": len(names)}


def _open(target: str, os_name: str) -> None:
    from ..terminal import programs

    if os_name == "win":
        proc.startfile(target)  # a fixed Settings page or site
        return
    if proc.run([programs.path("open"), target]).returncode != 0:
        raise FilesError("failed", "I couldn't open it.")


def update_page(os_name: str = "mac") -> dict:
    _open(UPDATE_PAGE["win" if os_name == "win" else "mac"], os_name)
    return {"op": "none"}


def speed_site(os_name: str = "mac") -> dict:
    _open(SPEED_SITE, os_name)
    return {"op": "none"}


# -- backup, encryption, firewall --------------------------------------------------------------------------------------
def _win_filehistory() -> bool:
    base = os.environ.get("LOCALAPPDATA", "")
    return bool(base) and os.path.exists(os.path.join(base, "Microsoft", "Windows", "FileHistory", "Configuration",
                                                      "Config1.xml"))


def backup_status(os_name: str = "mac") -> dict:
    if os_name == "win":
        return {"configured": _win_filehistory()}
    from ..terminal import programs

    tm = programs.path("tmutil")
    dest = proc.run([tm, "destinationinfo"])
    text = f"{dest.stdout}\n{dest.stderr}"
    if "No destinations configured" in text:
        return {"configured": False}
    if not re.search(r"^\s*(?:Name|Kind)\s*:", text, re.M):
        raise _unreadable()
    status = proc.run([tm, "status"]).stdout
    if re.search(r"Running\s*=\s*1", status):
        pct = _find(r'Percent\s*=\s*"?([\d.]+)', status)
        return {"configured": True, "running": True, "percent": round(float(pct) * 100) if pct else None}
    latest = proc.run([tm, "latestbackup"]).stdout
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})\d{2}", latest)
    return {"configured": True, "when": [int(x) for x in m.groups()] if m else None}


def _win_bitlocker() -> int | None:
    """Explorer's own BitLocker property for the system drive (no administrator needed): 1 on, 2 off."""
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        shell = proc.com_object("Shell.Application", dynamic=True)
        drive = os.environ.get("SystemDrive", "C:") + "\\"
        return int(shell.NameSpace(drive).Self.ExtendedProperty("System.Volume.BitLockerProtection"))
    except Exception:  # noqa: BLE001
        return None


def encryption(os_name: str = "mac") -> dict:
    if os_name == "win":
        text = _out("manage-bde", "-status", os.environ.get("SystemDrive", "C:"), os_name="win", ok=False)
        state = _find(r"Protection Status:\s*Protection (On|Off)", text)
        if state:
            return {"on": state == "On"}
        value = _win_bitlocker()
        return {"on": value == 1} if value in (1, 2) else {"on": None}
    state = _find(r"FileVault is (On|Off)", _out("fdesetup", "status", ok=False))
    if not state:
        raise _unreadable()
    return {"on": state == "On"}


def _win_firewall() -> bool | None:
    try:
        import winreg

        key = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\StandardProfile"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            return bool(winreg.QueryValueEx(k, "EnableFirewall")[0])
    except OSError:
        return None


def firewall(os_name: str = "mac") -> dict:
    if os_name == "win":
        return {"on": _win_firewall()}
    text = _out("socketfilterfw", "--getglobalstate", ok=False)
    state = _find(r"State\s*=\s*(\d)", text)
    return {"on": None if not state else state != "0"}


# -- devices and drives ------------------------------------------------------------------------------------------------
def _usb_names(items: list, out: list[str]) -> None:
    for item in items or []:
        name = str(item.get("_name") or "")
        if name and not re.search(r"(?i)bus$|host controller", name):
            out.append(name)
        _usb_names(item.get("_items"), out)


def _win_devices() -> tuple[list[str], list[str]]:
    try:
        import comtypes
        import comtypes.client
        import psutil

        comtypes.CoInitialize()
        wmi = proc.com_moniker(r"winmgmts:root\cimv2", dynamic=True)
        found = wmi.ExecQuery(
            "SELECT Name FROM Win32_PnPEntity WHERE PNPDeviceID LIKE 'USB%' OR PNPDeviceID LIKE 'BTHENUM%'")
        names = [str(n) for n in (proc.wmi_value(d, "Name") for d in found) if n]
        drives = [p.mountpoint for p in psutil.disk_partitions() if "removable" in p.opts]
        return names, drives
    except Exception as e:  # noqa: BLE001
        raise _unreadable() from e


def devices(os_name: str = "mac") -> dict:
    if os_name == "win":
        names, drives = _win_devices()
    else:
        try:
            data = json.loads(_out("system_profiler", "SPUSBDataType", "SPBluetoothDataType", "-json", timeout=40))
        except ValueError as e:
            raise _unreadable() from e
        names = []
        for bus in data.get("SPUSBDataType") or []:
            _usb_names([bus], names)
        for controller in data.get("SPBluetoothDataType") or []:
            for entry in controller.get("device_connected") or []:
                names += [str(k) for k in entry]
        drives = external_drives()
    return {"devices": list(dict.fromkeys(n[:60] for n in names))[:12], "drives": [d[:60] for d in drives][:8]}


def external_drives() -> list[str]:
    """macOS: the names of the volumes on external disks."""
    try:
        data = plistlib.loads(_out("diskutil", "list", "-plist", "external").encode())
    except (ValueError, plistlib.InvalidFileException, FilesError):
        return []
    names = []
    for disk in data.get("AllDisksAndPartitions") or []:
        for part in [disk, *(disk.get("Partitions") or []), *(disk.get("APFSVolumes") or [])]:
            if part.get("VolumeName") and part["VolumeName"] != "EFI":
                names.append(str(part["VolumeName"]))
    return names


# -- the network -------------------------------------------------------------------------------------------------------
def _local_ip() -> str:
    import socket

    import psutil

    stats = psutil.net_if_stats()
    for name, addrs in sorted(psutil.net_if_addrs().items()):
        if not (stats.get(name) and stats[name].isup):
            continue
        for a in addrs:
            if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254.")):
                return a.address
    return ""


def _strength(dbm: int) -> str:
    return "strong" if dbm >= -60 else "fair" if dbm >= -70 else "weak"


def network(os_name: str = "mac") -> dict:
    ssid, signal = "", ""
    if os_name == "win":
        text = _out("netsh", "wlan", "show", "interfaces", os_name="win", ok=False)  # never "key=": no passwords
        ssid = _find(r"(?m)^\s*SSID\s*:\s*(.+)$", text)
        pct = _find(r"(?m)^\s*Signal\s*:\s*(\d+)%", text)
        signal = "" if not pct else "strong" if int(pct) >= 70 else "fair" if int(pct) >= 45 else "weak"
    else:
        try:
            data = json.loads(_out("system_profiler", "SPAirPortDataType", "-json", timeout=40))
        except (ValueError, FilesError):
            data = {}
        for entry in data.get("SPAirPortDataType") or []:
            for card in entry.get("spairport_airport_interfaces") or []:
                info = card.get("spairport_current_network_information") or {}
                if info and not ssid:
                    ssid = str(info.get("_name") or "")
                    dbm = _find(r"(-\d+) dBm", str(info.get("spairport_signal_noise") or ""))
                    signal = _strength(int(dbm)) if dbm else ""
    ip = _local_ip()
    hidden = ssid.startswith("<")  # macOS hides the name from apps without location access
    return {"ssid": "" if hidden else ssid[:40], "hidden": hidden, "signal": signal, "ip": ip}


def internet_check(os_name: str = "mac") -> dict:
    from ..terminal import programs

    argv = [programs.path("ping", win=os_name == "win")]
    argv += ["-n", "3", "-w", "2000", PING_HOST] if os_name == "win" else ["-c", "3", "-t", "10", PING_HOST]
    r = proc.run(argv, timeout=20)
    if os_name == "win":
        return {"ok": r.returncode == 0 and "TTL=" in r.stdout.upper()}
    got = _find(r"(\d+) packets received", r.stdout)
    if not got:
        if re.search(r"(?i)cannot|no route|unreachable", f"{r.stdout}{r.stderr}"):
            return {"ok": False}
        raise _unreadable()
    avg = _find(r"= [\d.]+/([\d.]+)/", r.stdout)
    return {"ok": int(got) > 0, "replies": int(got), "ms": round(float(avg)) if avg else None}


def speed_test(os_name: str = "mac", cancel=None, progress=None) -> dict:
    if os_name == "win":
        return {"unsupported": True}
    from ..terminal import programs

    if progress:
        progress("Measuring (about half a minute)")
    try:
        r = proc.stream([programs.path("networkQuality"), "-s"], timeout=55, cancel=cancel)
    except proc.Stopped:
        raise FilesError("stopped", "Stopped the speed test.") from None
    down = _find(r"Downlink(?: capacity)?:\s*(?:capacity\s*)?([\d.]+)\s*Mbps", r.stdout)
    up = _find(r"Uplink(?: capacity)?:\s*(?:capacity\s*)?([\d.]+)\s*Mbps", r.stdout)
    if not down:
        raise _unreadable()
    return {"down": round(float(down)), "up": round(float(up)) if up else None}
