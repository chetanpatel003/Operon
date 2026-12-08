"""Phase 9: command output shaped like the real thing, with made-up names, and the identifiers that must never
reach a fact line, the model or the trace planted in it (SECRETS)."""

from __future__ import annotations

import json
import plistlib

SECRETS = ("C02XG0FDH7JY", "a4:83:e7:1b:2c:3d", "564D3A1B-9F2C-4E8A-B7D1-0C5E6F7A8B9C", "hunter2-wifi-pass",
           "00008103-000A1D2E3C42001E", "4C4C4544-0042-3510-8057-B4C04F573232")

POWER = f"""Power:
    Battery Information:
      Model Information:
          Serial Number: {SECRETS[0]}
          Device Name: bq20z451
      Charge Information:
          State of Charge (%): 80
      Health Information:
          Cycle Count: 214
          Condition: Normal
          Maximum Capacity: 91%
    Hardware UUID: {SECRETS[2]}
"""
PMSET = "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1234567)\t80%; discharging; 3:20 remaining\n"
UPDATES = """Software Update Tool

Finding available software
Software Update found the following new or updated software:
* Label: macOS Sequoia 15.2-24C101
	Title: macOS Sequoia 15.2, Version: 15.2, Size: 3000KiB, Recommended: YES, Action: restart,
* Label: Safari18.2
	Title: Safari, Version: 18.2, Size: 150KiB, Recommended: YES,
"""
DEVICES = json.dumps({
    "SPUSBDataType": [{"_name": "USB31Bus", "_items": [
        {"_name": "USB Receiver", "serial_num": SECRETS[0]},
        {"_name": "Hub", "_items": [{"_name": "Backup Disk", "serial_num": SECRETS[0]}]}]}],
    "SPBluetoothDataType": [{
        "controller_properties": {"controller_address": SECRETS[1]},
        "device_connected": [{"Magic Keyboard": {"device_address": SECRETS[1], "device_serialNumber": SECRETS[0]}}],
        "device_not_connected": [{"Old Speaker": {"device_address": SECRETS[1]}}]}],
})
DISKS = plistlib.dumps({"AllDisksAndPartitions": [{"DeviceIdentifier": "disk4", "Partitions": [
    {"DeviceIdentifier": "disk4s1", "VolumeName": "Backup Disk", "VolumeUUID": SECRETS[2]}]}]}).decode()
AIRPORT = json.dumps({"SPAirPortDataType": [{"spairport_airport_interfaces": [{
    "_name": "en0", "spairport_wireless_mac_address": SECRETS[1],
    "spairport_current_network_information": {"_name": "Home Network", "spairport_signal_noise": "-52 dBm / -90 dBm",
                                              "spairport_network_bssid": SECRETS[1]}}]}]})
NETSH = f"""
    Name                   : Wi-Fi
    Physical address       : {SECRETS[1]}
    SSID                   : Home Network
    BSSID                  : {SECRETS[1]}
    Signal                 : 86%
"""
PING = """PING 1.1.1.1 (1.1.1.1): 56 data bytes
64 bytes from 1.1.1.1: icmp_seq=0 ttl=57 time=11.9 ms

--- 1.1.1.1 ping statistics ---
3 packets transmitted, 3 packets received, 0.0% packet loss
round-trip min/avg/max/stddev = 11.201/12.480/14.020/1.100 ms
"""
SPEED = """==== SUMMARY ====
Uplink capacity: 21.532 Mbps
Downlink capacity: 214.708 Mbps
"""
TM_DESTINATION = f"""> ==================================================
Name          : Backup Disk
Kind          : Local
ID            : {SECRETS[5]}
"""
TM_STATUS = "Backup session status:\n{\n    Running = 0;\n}\n"
TM_LATEST = "/Volumes/.timemachine/Backup Disk/2026-12-05-181500.backup/2026-12-05-181500.backup\n"
BATTERY_XML = """<?xml version="1.0" encoding="utf-8"?>
<BatteryReport xmlns="http://schemas.microsoft.com/battery/2012"><Batteries><Battery>
<Id>DELL</Id><SerialNumber>C02XG0FDH7JY</SerialNumber><DesignCapacity>50000</DesignCapacity>
<FullChargeCapacity>41000</FullChargeCapacity><CycleCount>309</CycleCount></Battery></Batteries></BatteryReport>
"""

MAC = {
    "system_profiler SPPowerDataType": POWER, "pmset": PMSET, "softwareupdate": UPDATES,
    "system_profiler SPUSBDataType": DEVICES, "system_profiler SPAirPortDataType": AIRPORT, "diskutil list": DISKS,
    "tmutil destinationinfo": TM_DESTINATION, "tmutil status": TM_STATUS, "tmutil latestbackup": TM_LATEST,
    "fdesetup": "FileVault is On.\n", "socketfilterfw": "Firewall is enabled. (State = 1)\n", "ping": PING,
    "networkquality": SPEED, "lpstat": "system default destination: HP_LaserJet\n",
    "netsh": NETSH, "winget upgrade": "Name  Id  Version  Available\n------------------------------\n"
                                      "VLC   VideoLAN.VLC  3.0.1  3.0.2\n1 upgrades available.\n",
}
