"""The design's rule (docs/companion-architecture.md, section 8): profiles
never call OS code; only the platform layer does. No profile, loop, router
or session file imports an OS module, directly or as a name from one."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent / "backend"
COMPANION = BACKEND / "companion"
CHECKED = ["session.py", "loop.py", "router.py", "router_rules.py", "profiles.py", "act.py", "context.py",
           "prompt.py",     # F35: the OS comes from the platform layer
           "tasks.py",      # phase 3: the task record makes no OS calls
           "scope.py",      # phase 4: the scope is built from words (it only resolves paths)
           "gate.py",       # phase 4: the trust gate is a table in code
           "../skills.py"]  # F34: teach mode and the journal go through the platform layer too
# No checked file asks Python which OS it runs on: the platform layer says (F35).
OS_CHECKS = ("sys.platform", "os.name", "platform.system(")
# Companion modules that are OS code (behind backend/companion/platform/), and OS libraries.
OS_MODULES = {"ax", "uia", "macos", "displays", "capture", "winclip"}
OS_LIBRARIES = {"ctypes", "Quartz", "AppKit", "ApplicationServices", "Foundation", "objc", "comtypes", "webbrowser",
                "win32api", "win32gui", "pywinauto", "pyautogui", "mss"}


def _imports(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level and not mod:          # from . import a, b
                found += [a.name for a in node.names]
            elif node.level:                    # from .x import y
                found.append(mod)
            else:                               # from PIL import ImageGrab
                found += [mod] + [f"{mod}.{a.name}" for a in node.names]
    return found


@pytest.mark.parametrize("name", CHECKED)
def test_no_os_module_is_imported(name):
    bad = []
    for imp in _imports(COMPANION / name):
        head = imp.split(".")[0]
        if head in OS_MODULES or head in OS_LIBRARIES or imp == "PIL.ImageGrab":
            bad.append(imp)
    assert not bad, f"{name} imports OS code {bad}: go through backend.companion.platform"


def test_the_check_catches_an_os_import(tmp_path):
    f = tmp_path / "x.py"
    f.write_text("from . import capture, brain\nfrom .uia import elements\nimport ctypes\nfrom PIL import ImageGrab\n")
    imps = _imports(f)
    assert {"capture", "uia", "ctypes", "PIL.ImageGrab"} <= set(imps)


@pytest.mark.parametrize("name", ["prompt.py", "tasks.py"])
def test_the_os_comes_from_the_platform_layer(name):
    text = (COMPANION / name).read_text(encoding="utf-8")
    code = "\n".join(line.split("#")[0] for line in text.splitlines())
    found = [c for c in OS_CHECKS if c in code.replace("_platform.system()", "")]
    assert not found, f"{name} checks the OS itself ({found}): ask platform.get().os_name()"
