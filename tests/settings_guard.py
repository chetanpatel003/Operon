"""Bug 105: a test that leaves a setting changed makes later tests fail for no reason of their own (the eval runners' main()
turned the cards back on for the rest of the run: 166 failures in files that pass alone). conftest.py notes the settings
before each test; one that is different after it fails that test, by name, and is put back.

A setting: an upper-case name with a plain value in one of this repo's modules, that its own module never reassigns
(`global NAME`: that is state, not a setting). And the environment."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parent.parent) + os.sep
PLAIN = (bool, int, float, str, bytes, tuple, frozenset, type(None))
_NAME = re.compile(r"_?[A-Z][A-Z0-9_]*$")
_GLOBAL = re.compile(r"^\s+global +([\w, ]+)", re.M)
_MISSING = object()
_seen: dict = {}  # module name -> (the module, its settings' names)


def _names(mod) -> tuple:
    try:
        text = Path(mod.__file__).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    own = {n.strip() for line in _GLOBAL.findall(text) for n in line.split(",")}
    return tuple(n for n, v in list(vars(mod).items()) if _NAME.match(n) and n not in own and isinstance(v, PLAIN))


def take() -> tuple[dict, dict]:
    """The settings of every module of ours loaded now, and the environment."""
    now = {}
    for name, mod in list(sys.modules.items()):
        if name not in _seen or _seen[name][0] is not mod:
            f = getattr(mod, "__file__", None)
            ours = isinstance(f, str) and f.startswith(ROOT) and f.endswith(".py")
            _seen[name] = (mod, _names(mod) if ours else ())
        for n in _seen[name][1]:
            now[name, n] = vars(mod).get(n, _MISSING)
    return now, {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}


def put_back(before: tuple[dict, dict]) -> list[str]:
    """What is not as it was at `before`, each put back."""
    left = []
    (settings, env), (now, env_now) = before, take()
    for (name, n), was in settings.items():
        is_ = now.get((name, n), was)
        if is_ is not was and (type(is_) is not type(was) or is_ != was):
            left.append(f"{name}.{n} is {is_!r:.60}, was {was!r:.60}" if is_ is not _MISSING else f"{name}.{n} is gone")
            setattr(sys.modules[name], n, was)
    for k in sorted(env.keys() | env_now.keys()):
        if env.get(k) != env_now.get(k):
            left.append(f"the environment's {k}")  # never its value
            os.environ.pop(k, None)
            if k in env:
                os.environ[k] = env[k]
    return left
