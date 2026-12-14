"""PR F: a Chrome window's Accessibility tree, shaped like Chetan's real one (15 Dec 2026: about 2,640 nodes in the
real window, one AXWebArea, deep). Nodes are already in ax._read's form ({"AXRole", ..., "rect", "children"}), so the
walks run on it with ax._read replaced by identity. Made-up content only."""

from __future__ import annotations


def node(role, name="", rect=(0, 0, 10, 10), children=(), **kw):
    return {"AXRole": role, "AXSubrole": kw.pop("subrole", ""), "AXTitle": "", "AXDescription": name, "AXHelp": "",
            "AXPlaceholderValue": "", "AXIdentifier": kw.pop("ident", ""), "AXValue": kw.pop("value", None),
            "AXEnabled": True, "AXSelected": None, "AXExpanded": None, "rect": list(rect), "children": list(children)}


def chrome_window(filler: int = 2600, depth: int = 10, player_depth: int = 24):
    """The real window (0,36,1470,920): tab strip (many tabs), toolbar (Back, Forward, Reload, the address field,
    extension buttons), then the content: `depth` nested groups, the AXWebArea, and the YouTube player's controls
    `player_depth` groups inside the page (a watch page's player is deep in the DOM), beside `filler` nodes of video
    tiles. Returns (window, web_area, full_screen_button)."""
    tabs = node("AXTabGroup", "tabs", (0, 36, 1470, 40), [node("AXTab", f"Tab {i}", (i * 60, 40, 58, 30)) for i in range(40)])
    tools = node("AXToolbar", "", (0, 76, 1470, 40), [
        node("AXButton", "Back", (8, 80, 28, 28)), node("AXButton", "Forward", (40, 80, 28, 28)),
        node("AXButton", "Reload", (72, 80, 28, 28)),
        node("AXTextField", "Address and search bar", (110, 80, 900, 28), value="youtube.com/watch?v=xyz"),
        *[node("AXButton", f"Extension {i}", (1100 + i * 30, 80, 28, 28)) for i in range(30)]])
    fullscreen = node("AXButton", "Full screen (f)", (1380, 560, 40, 36))
    player = node("AXGroup", "Player", (40, 130, 1380, 480), [
        node("AXButton", "Play (k)", (50, 560, 40, 36)), node("AXButton", "Mute (m)", (100, 560, 40, 36)),
        node("AXSlider", "Seek slider", (50, 540, 1360, 10)), node("AXButton", "Settings", (1330, 560, 40, 36)),
        fullscreen])
    tiles = [node("AXGroup", "", (40, 640 + (i % 40) * 6, 300, 5),
                  [node("AXLink", f"Video {i}", (40, 640 + (i % 40) * 6, 300, 5))]) for i in range(filler // 2)]
    deep = player
    for i in range(player_depth):
        deep = node("AXGroup", "", (40, 130, 1380, 480), [deep])
    web = node("AXWebArea", "Spider-Man trailer - YouTube", (0, 116, 1470, 840), [*tiles, deep])
    inner = web
    for i in range(depth):
        inner = node("AXGroup", "", (0, 116, 1470, 840), [inner])
    win = node("AXWindow", "Spider-Man trailer - YouTube", (0, 36, 1470, 920), [tabs, tools, inner],
               subrole="AXStandardWindow")
    return win, web, fullscreen


def count(n) -> int:
    return 1 + sum(count(c) for c in n["children"])
