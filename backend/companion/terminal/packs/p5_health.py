"""P5, health and info: reads only (platform/health.py). Memory, processes and
disk are phase 8's verbs. Installing system updates needs an administrator:
the line says so and offers the page."""

from ..command import READ
from ..pack import Pack, Verb, register

P = "P5"
HEALTH = "backend.companion.platform.health"


def _read(name: str, what: str) -> Verb:
    return Verb(name, P, READ, f"{HEALTH}:{name}", {"": "{summary}"}, what=what)


PACK = register(Pack(P, "Health and info",
                     "Battery health, updates, backup, encryption, firewall, connected devices, Wi-Fi, the internet "
                     "and its speed.",
                     default_on=True, verbs=(
    _read("battery_health", "Battery charge, cycles and condition."),
    _read("os_status", "System version and time since the last restart."),
    _read("updates", "Updates waiting (installing them needs an administrator)."),
    _read("update_page", "Open Software Update or Windows Update."),
    _read("backup_status", "Time Machine or File History."),
    _read("encryption", "FileVault or BitLocker."),
    _read("firewall", "Whether the firewall is on."),
    _read("devices", "Connected devices and drives."),
    _read("network", "Wi-Fi name and signal, and the local address."),
    _read("internet_check", "Whether the internet answers."),
    _read("speed_test", "Download and upload speed (macOS)."),
    _read("speed_site", "Open a speed-test site."),
    Verb("disk_report", P, READ, "backend.companion.platform.walk:disk_report", {"": "{summary}"},
         what="Free space and the biggest folders in your home (F102)."),
)))
