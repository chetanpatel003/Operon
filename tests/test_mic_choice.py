"""Always-on listening never uses a Bluetooth headset mic (it would drop the
earphones to call-quality audio); talking prefers the built-in mic too."""

from backend.voice import devices

BT = {"index": 1, "name": "Microphone (OnePlus Buds 3)", "bluetooth": True, "default": True}
BUILTIN = {"index": 2, "name": "Microphone Array (Realtek(R) Au", "bluetooth": False, "default": False}


def _with(monkeypatch, mics, chosen="auto", live=True):
    monkeypatch.setattr(devices, "inputs", lambda: mics)
    monkeypatch.setattr(devices.app_settings, "load", lambda: {"mic_device": chosen})
    monkeypatch.setattr(devices, "is_live", lambda index: live)


def test_talk_uses_windows_default_even_if_bluetooth(monkeypatch):
    _with(monkeypatch, [BT, BUILTIN])
    assert devices.pick_input("talk") == (1, "default")


def test_silence_is_noticed():
    devices._watched.clear(); devices._heard.clear()
    devices._watched[7] = 0.0  # listened to for a long time, never heard anything
    assert devices.seems_muted(7) is True
    devices.report_level(7, 0.05)
    assert devices.seems_muted(7) is False


def test_background_listening_never_uses_bluetooth(monkeypatch):
    _with(monkeypatch, [BT, BUILTIN])
    assert devices.pick_input("wake") == (2, "avoid-bluetooth")


def test_only_bluetooth_pauses_wake_but_talk_still_works(monkeypatch):
    _with(monkeypatch, [BT])
    assert devices.pick_input("wake") == (None, "bluetooth-only")
    assert devices.pick_input("talk") == (1, "default")


def test_non_bluetooth_default_is_used(monkeypatch):
    _with(monkeypatch, [{**BUILTIN, "default": True}, {**BT, "default": False}])
    assert devices.pick_input("wake") == (2, "default")


def test_user_choice_wins(monkeypatch):
    _with(monkeypatch, [BT, BUILTIN], chosen="Microphone (OnePlus Buds 3)")
    assert devices.pick_input("wake") == (1, "chosen")


def test_bluetooth_names_detected_from_handsfree_driver():
    devs = [{"name": "Headset (@System32\drivers\bthhfenum.sys,#2;%1 Hands-Free%0\r\n;(OnePlus Buds 3))"}]
    bt = devices._bt_names(devs)
    assert devices.is_bluetooth("Microphone (OnePlus Buds 3)", bt)
    assert not devices.is_bluetooth("Microphone Array (Realtek(R) Au", bt)
