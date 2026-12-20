"""Live, 20 Dec: the Mac hung while Accessibility was being granted. The key tap's wait loop made the tap every 2 s with
no question first; a key tap made without permission can raise a macOS permission request of its own, so they piled up
while System Settings was open. The loop now asks silently (AXIsProcessTrusted, which never prompts) and makes the tap
only once it is granted. A source-level guard: the Rust shell has no test of its own for this."""

from __future__ import annotations

import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "src-tauri" / "src" / "companion_mac.rs").read_text(encoding="utf-8")


def _tap_thread() -> str:
    start = SRC.index("fn run_tap_thread()")
    return SRC[start:SRC.index("// ----", start)]


def test_the_tap_is_made_only_after_a_silent_trust_check():
    body = _tap_thread()
    check, create = body.index("ask_accessibility(false)"), body.index("CGEventTapCreate(")
    assert check < create


def test_the_silent_check_never_prompts():
    fn = SRC[SRC.index("fn ask_accessibility("):]
    fn = fn[:fn.index("\n}\n") + 3]
    quiet = fn[:fn.index("let keys")]
    assert "AXIsProcessTrusted()" in quiet and "kAXTrustedCheckOptionPrompt" not in quiet


def test_the_permission_prompt_is_asked_once_a_launch_not_in_the_wait_loop():
    assert "ask_accessibility(true)" not in _tap_thread()
    assert len(re.findall(r"ask_accessibility\(true\)", SRC)) == 1


def test_a_safe_start_without_the_hook_exists_and_slow_handlers_are_logged():
    assert "OCULIZ_NO_TAP" in _tap_thread()
    assert "slow key/mouse handler" in SRC
