"""Read-only accessibility dump of one app's front window, to see how its
controls are built (F11: System Settings' sidebar). It only reads: it never
activates, clicks or types. Text fields' values are not printed.

    .venv/bin/python -m backend.companion.platform.diag "System Settings"

Needs Accessibility for the terminal it runs in.
"""

from __future__ import annotations

import sys

from ...same_name import fold


def dump(app_name: str, max_depth: int = 9, max_nodes: int = 400) -> int:
    from .. import ax, macos

    if macos.accessibility_allowed() is False:
        print("Accessibility isn't allowed for this terminal (System Settings > Privacy & Security > Accessibility).")
        return 2
    wins = [w for w in macos._list_windows() if fold(w["owner"]) == fold(app_name) and w["layer"] == 0]
    if not wins:
        print(f"No open window of {app_name!r} on screen.")
        return 1
    w = wins[0]
    app = ax._app(w["pid"])
    root = ax._window_for(app, w["rect"])
    if root is None:
        print("Its accessibility window wasn't found.")
        return 1
    count = 0
    stack = [(root, 0)]
    while stack and count < max_nodes:
        el, depth = stack.pop()
        a = ax._read(el)
        if not a:
            continue
        count += 1
        role = a.get("AXRole", "")
        text = a.get("AXTitle") or a.get("AXDescription") or ""
        v = a.get("AXValue")
        value = (v if isinstance(v, str) else "") if role == "AXStaticText" else ("<value>" if v not in (None, "") else "")
        print(f"{'  ' * depth}{role}{('/' + a['AXSubrole']) if a.get('AXSubrole') else ''}"
              f"{(' title=' + repr(text[:40])) if text else ''}{(' text=' + repr(value[:40])) if value else ''}"
              f" {a.get('rect')}")
        if depth < max_depth:
            stack.extend((c, depth + 1) for c in reversed(a["children"][:40]))
    print(f"-- {count} elements")
    return 0


if __name__ == "__main__":
    sys.exit(dump(sys.argv[1] if len(sys.argv) > 1 else "System Settings"))
