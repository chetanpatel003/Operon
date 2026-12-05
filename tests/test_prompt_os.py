"""F35: the prompt's computer line and app names take the OS from the
platform layer, so a recording replays with its own OS whatever the test
machine is."""

from __future__ import annotations

import pytest

from backend.companion import platform, prompt
from backend.companion.platform.base import NoPlatform
from backend.companion.platform.fake import FakePlatform

SNAP = {"monitor": {"x": 0, "y": 0, "w": 1280, "h": 720}, "elements": {}, "app_windows": []}


@pytest.fixture
def use():
    prev = platform.get()

    def install(p):
        platform.install(p)

    yield install
    platform.install(prev)


def test_a_windows_platform_gets_windows_steps(use):
    use(FakePlatform({**SNAP, "platform": "win32"}))
    line = prompt.computer_line()
    assert line.startswith("Computer: a Windows PC") and "Never Mac steps" in line
    assert prompt.app_name({"process": "explorer.exe", "title": "Docs"}) == "explorer.exe"


def test_a_mac_platform_gets_mac_steps(use):
    use(FakePlatform({**SNAP, "platform": "darwin"}))
    line = prompt.computer_line()
    assert line.startswith("Computer: a Mac") and "Never Windows steps" in line
    assert prompt.app_name({"process": "finder", "title": "Docs"}) == "Finder"


def test_no_platform_names_the_system(use):
    use(NoPlatform())
    assert prompt.computer_line().startswith("Computer: ") and "Mac" not in prompt.computer_line()
