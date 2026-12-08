"""Guide placement: a sharp ring only on what the computer confirmed. Name matching refuses coin tosses, numbers off
the screen are never drawn, a mark that nothing confirms is called a guess, text on screen can confirm a spot, and a
finished step isn't ringed again."""

from __future__ import annotations

import sys
import time

import pytest

from backend.companion import anchor, loop, ocr, script, session, uia
from backend.companion.displays import Monitor
from backend.companion.platform.base import Shot

W, H = 1280, 720


def shot(age_s: float = 0.0, full=None) -> Shot:
    s = Shot(b64="", w=W, h=H, monitor=Monitor(0, 0, 0, W, H, 1.0, True), full=full)
    s.taken_at = time.time() - age_s
    return s


def ctl(i, name, rect, kind="button", **kw):
    return {"id": i, "name": name, "kind": kind, "rect": rect, "enabled": True, **kw}


def parse(line: str, controls=()):
    cmds = script.ScriptParser(W, H, list(controls)).feed(line + "\n")
    assert len(cmds) == 1, cmds
    return cmds[0]


class Screen:
    """Stands in for the platform: what the hit-test sees at any point."""

    def __init__(self, hit=None):
        self.hit = hit

    def element_at(self, px, py, full=False):
        return self.hit


@pytest.fixture
def screen(monkeypatch):
    s = Screen()
    monkeypatch.setattr(session.platform, "get", lambda: s)
    return s


# -- matching ----------------------------------------------------------------------------------------------------------

TWO_SAVES = [ctl(1, "Save", [100, 100, 80, 30]), ctl(2, "Save", [600, 100, 80, 30])]


def test_two_controls_with_the_same_name_and_a_spot_between_them_are_not_guessed():
    c = parse('target(340, 100, 80, 30, "Save")', TWO_SAVES)  # about halfway
    assert not c.args.get("snapped") and "control" not in c.args


def test_the_spot_decides_between_same_names_when_it_is_clearly_one_of_them():
    assert parse('target(590, 95, 100, 40, "Save")', TWO_SAVES).args["control"] == 2
    assert parse('target(210, 100, 80, 30, "Save")', TWO_SAVES).args["control"] == 1


def test_a_single_name_match_wins_wherever_the_spot_is():
    c = parse('ring(900, 600, 80, 30, "Export")', [ctl(1, "Export", [100, 40, 90, 30])])
    assert c.args["control"] == 1 and c.args["source"] == "control"


def test_a_different_name_under_the_spot_is_not_snapped_to():
    c = parse('ring(102, 102, 60, 24, "Print")', [ctl(1, "Share", [100, 100, 80, 30])])
    assert not c.args.get("snapped") and c.args.get("source") != "control"


def test_an_almost_identical_box_is_trusted_even_with_another_name():
    c = parse('ring(101, 101, 79, 29, "Print")', [ctl(1, "Share", [100, 100, 80, 30])])
    assert c.args["control"] == 1


@pytest.mark.parametrize("label,name,agree", [
    ("Export", "Export as PDF", True), ("email field", "Email address", True), ("text box", "Message", None),
    ("here", "Share", None), ("Print", "Share", False), ("Save", "", None),
])
def test_names_agree(label, name, agree):
    assert script.names_agree(label, name) is agree


# -- the last gate -----------------------------------------------------------------------------------------------------

def test_numbers_off_the_screen_draw_nothing(screen):
    c = parse('target(80, 900, 430, 40, "Reload")')  # y = 900 on a 720 screen: was a 6 px sliver on the edge
    args = session._snap(c, shot())
    assert args["source"] == "none" and not args.get("snapped")
    assert c.raw == [80, 900, 430, 40]


def test_nothing_confirms_it_so_it_is_a_guess(screen):
    args = session._snap(parse('ring(300, 300, 80, 30, "Reload")'), shot())
    assert args["source"] == "guess" and not args.get("snapped")


def test_the_hit_test_confirms_a_spot_with_a_matching_name(screen):
    screen.hit = {"name": "Reload page", "kind": "button", "rect": [296, 296, 90, 36]}
    args = session._snap(parse('ring(300, 300, 80, 30, "Reload")'), shot())
    assert args["source"] == "control" and args["snapped"] and (args["x"], args["w"]) == (296, 90)


def test_the_hit_test_does_not_ring_something_named_otherwise(screen):
    screen.hit = {"name": "Share", "kind": "button", "rect": [296, 296, 140, 40]}
    args = session._snap(parse('ring(300, 300, 80, 30, "Print")'), shot())
    assert args["source"] == "guess" and (args["x"], args["w"]) == (300, 80)


def test_text_on_screen_confirms_a_spot_but_is_never_clickable(screen, monkeypatch):
    class Index:
        def find(self, label, near=None):
            return (520.0, 210.0, 64.0, 16.0) if label == "Subtotal" else None

    monkeypatch.setattr(ocr, "for_shot", lambda s: Index())
    args = session._snap(parse('target(300, 300, 80, 30, "Subtotal")'), shot())
    assert args["source"] == "text" and (args["x"], args["y"]) == (520, 210) and not args.get("snapped")


def test_a_target_that_changed_while_the_model_thought_is_no_longer_certain(screen):
    controls = [ctl(1, "Export", [100, 40, 90, 30])]
    c = parse("target(#1)", controls)
    screen.hit = {"name": "Advertisement", "kind": "link", "rect": [0, 0, 1280, 200]}
    assert session._snap(c, shot(age_s=0.5), controls)["source"] == "control"  # fresh: no second look
    stale = session._snap(c, shot(age_s=8), controls)
    assert stale["source"] == "guess" and not stale["snapped"]


def test_a_name_two_controls_share_is_not_auto_ringed():
    assert session._control_named_in('Click "Delete" to remove it.',
                                     [ctl(1, "Delete", [10, 10, 60, 20]), ctl(2, "Delete", [10, 90, 60, 20])]) is None


# -- finished ----------------------------------------------------------------------------------------------------------

class G:
    skill = None
    plan = ["Click New Folder"]
    current = 1
    target_fp = {"name": "New Folder", "kind": "button"}


def test_the_last_steps_control_is_not_ringed_again():
    new = ctl(3, "New Folder", [10, 10, 80, 30])
    assert loop._repeats_a_finished_step(G(), {"on_target": True}, new)
    assert not loop._repeats_a_finished_step(G(), {"on_target": False}, new)  # the click missed: ring it again
    assert not loop._repeats_a_finished_step(G(), {"on_target": True}, ctl(4, "Create", [10, 10, 80, 30]))
    g = G()
    g.plan, g.current = ["Click Next", "Click Next again"], 2
    g.target_fp = {"name": "Next"}
    assert not loop._repeats_a_finished_step(g, {"on_target": True}, ctl(5, "Next", [1, 1, 9, 9]))  # the plan says twice
    g = G()
    g.plan = ["Click New Folder", "Name it"]
    assert not loop._repeats_a_finished_step(g, {"on_target": True}, new)  # not the last step yet


# -- names for unnamed icons -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("aid,name", [("btnExportPdf", "Export Pdf"), ("save_as", "save as"), ("1234", ""),
                                      ("{7c1b}", ""), ("a", ""), ("b8f3a2c1-0000", "")])
def test_name_from_automation_id(aid, name):
    assert uia.name_from_id(aid) == name


# -- text recognition --------------------------------------------------------------------------------------------------

def word(text, x, y, line=0, w=None):
    return (text, (x, y, w or 10 * len(text), 14), line)


def test_phrases_join_neighbouring_words_but_not_across_a_wide_gap():
    words = [word("Export", 100, 10), word("as", 166, 10), word("PDF", 192, 10), word("Total", 600, 10)]
    assert len(ocr.phrases(words, ["export", "as", "pdf"])) == 1
    assert ocr.phrases(words, ["pdf", "total"]) == []  # two columns, not one label
    assert ocr.phrases(words, ["print"]) == []


def test_the_same_text_twice_needs_a_clearly_nearer_one():
    boxes = [(100.0, 10.0, 40.0, 14.0), (600.0, 10.0, 40.0, 14.0)]
    assert ocr.pick(boxes, (590, 15)) == boxes[1]
    assert ocr.pick(boxes, (370, 15)) is None
    assert ocr.pick(boxes, None) is None


@pytest.mark.skipif(sys.platform != "win32" or not ocr.available(), reason="Windows text recognition")
def test_windows_reads_text_where_it_is_drawn():
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype("segoeui.ttf", 15)
    draw.text((420, 300), "Subtotal", fill="black", font=font)
    draw.text((700, 500), "Export as PDF", fill="black", font=font)
    index = ocr.TextIndex(img, W, H)
    index.job.result(timeout=20)  # the first recognition loads the engine
    x, y, w, h = index.find("Subtotal column", near=(100, 100))
    assert abs(x - 420) <= 4 and 296 <= y <= 308 and 40 <= w <= 70
    x, y, w, h = index.find("Click the Export as PDF button")
    assert abs(x - 700) <= 4 and 80 <= w <= 110
    assert index.find("Print") is None


def test_a_tilted_reading_is_turned_back_onto_the_picture():
    assert ocr.upright((10, 20, 30, 8), 0.0, 400, 300) == (10, 20, 30, 8)
    x, y, w, h = ocr.upright((290, 146, 20, 8), 90.0, 400, 300)  # 100 px right of centre -> 100 px below it
    assert (round(x), round(y), w, h) == (190, 246, 20, 8)


# -- two or three namesakes --------------------------------------------------------------------------------------------

def test_two_controls_with_that_very_name_are_numbered_not_picked(screen):
    c = parse('target(340, 300, 80, 30, "Save")', TWO_SAVES)
    args = session._snap(c, shot(), TWO_SAVES)
    assert args["source"] == "choice" and not args.get("snapped")
    assert [b["x"] for b in args["choices"]] == [100, 600]  # reading order: 1 is the left one


def test_a_crowd_of_namesakes_is_not_numbered(screen):
    many = [ctl(i, "Edit", [100, 60 * i, 60, 24]) for i in range(1, 6)]
    assert script.twins("Edit", many) == []
    assert script.twins("Edit", many[:1]) == []
    assert script.twins("Print", many[:2]) == []


# -- following the target ----------------------------------------------------------------------------------------------

class Desk(Screen):
    """A window with controls, for anchor.make and anchor.check."""

    def __init__(self):
        super().__init__()
        self.win = {"hwnd": 7, "rect": [0, 0, 1000, 700]}
        self.listed = []

    def windows(self, area=None, point=None):
        return type("Wins", (), {"popups": [], "stack": [self.win] if self.win else []})()

    def snapshot(self, window, area, timeout=0.9, keep_unnamed=False):
        return self.listed


@pytest.fixture
def desk(monkeypatch):
    d = Desk()
    monkeypatch.setattr(anchor.platform, "get", lambda: d)
    return d


EXPORT = ctl(1, "Export", [100, 40, 90, 30])


def made(desk, controls=(EXPORT,), source="control"):
    return anchor.make([100, 40, 90, 30], source, EXPORT if source == "control" else None, list(controls))


def test_the_ring_stays_while_its_control_is_there(desk):
    desk.hit = {"name": "Export", "kind": "button", "rect": [100, 40, 90, 30]}
    assert anchor.check(made(desk)) == {"state": "there"}


def test_the_ring_follows_a_control_found_again(desk):
    a = made(desk)
    desk.hit = {"name": "Summary", "kind": "text", "rect": [90, 30, 400, 60]}  # scrolled: something else is there
    desk.listed = [ctl(1, "Export", [100, 240, 90, 30])]
    assert anchor.check(a) == {"state": "moved", "screen": [100, 240, 90, 30], "window": [0, 0, 1000, 700]}
    desk.listed = []
    assert anchor.check(a) == {"state": "gone"}


def test_a_namesake_is_never_taken_for_the_target(desk):
    a = made(desk, controls=[EXPORT, ctl(2, "Export", [100, 400, 90, 30])])
    desk.hit = {"name": "Summary", "kind": "text", "rect": [90, 30, 400, 60]}
    desk.listed = [ctl(2, "Export", [100, 200, 90, 30])]  # the other one is all that's left in view
    assert anchor.check(a) == {"state": "gone"}


def test_an_unreadable_screen_leaves_the_ring_alone(desk):
    assert anchor.check(made(desk)) == {"state": "unknown"}


def test_a_text_or_guess_mark_follows_its_window(desk):
    a = made(desk, source="text")
    assert anchor.check(a) == {"state": "there"}
    desk.win = {"hwnd": 7, "rect": [50, 20, 1000, 700]}
    assert anchor.check(a) == {"state": "moved", "screen": [150, 60, 90, 30], "window": [50, 20, 1000, 700]}
    desk.win = {"hwnd": 7, "rect": [0, 0, 800, 700]}
    assert anchor.check(a) == {"state": "gone"}  # resized
    desk.win = None
    assert anchor.check(a) == {"state": "gone"}  # closed or minimised


def test_nothing_to_follow_without_a_mark(desk):
    assert anchor.make([1, 2, 3, 4], "none", None, []) is None
    assert anchor.check({"screen": []}) == {"state": "unknown"}


# -- found by the live placement check ---------------------------------------------------------------------------------

def test_a_name_that_is_only_part_of_the_label_counts_only_where_the_model_points():
    controls = [ctl(1, "Export", [100, 40, 90, 30])]
    far = parse('target(700, 500, 40, 40, "Export Pdf")', controls)  # another thing that shares a word
    assert not far.args.get("snapped") and "control" not in far.args
    assert parse('target(104, 42, 80, 26, "Export Pdf")', controls).args["control"] == 1
    off = parse('target(100, 900, 90, 30, "Export Pdf")', controls)  # no spot at all
    assert "control" not in off.args


@pytest.mark.skipif(sys.platform != "win32", reason="Windows UI Automation")
def test_the_hit_test_answers_on_plain_space(monkeypatch):
    """comtypes hands back a NULL pointer (falsy, not None) above the top of the tree; reading it raised, so every
    plain spot answered "nothing there" and a ring could not be seen to have lost its control."""

    class Null:
        def __bool__(self):
            return False

        def __getattr__(self, name):
            raise ValueError("NULL COM pointer access")

    class Text:
        CurrentProcessId, CurrentControlType, CurrentName = 1, 50020, "Total due"
        CurrentAutomationId = CurrentClassName = CurrentHelpText = ""
        CurrentIsPassword = False
        CurrentBoundingRectangle = type("R", (), {"left": 10, "top": 20, "right": 90, "bottom": 40})()

    class UIA:
        ControlViewWalker = type("W", (), {"GetParentElement": staticmethod(lambda el: Null())})()

        def ElementFromPoint(self, pt):
            return Text()

    monkeypatch.setattr(uia, "_uia", lambda: UIA())
    monkeypatch.setitem(uia._state, "mod", type("M", (), {"tagPOINT": staticmethod(lambda x, y: (x, y))}))
    got = uia._element_at(15, 25)
    assert got and got["name"] == "Total due" and got["rect"] == [10, 20, 80, 20]


# -- the Mac's side (logic only: the real Vision and Accessibility calls need a Mac) -------------------------------------

class _Box:
    def __init__(self, x, y, w, h):
        self.r = type("R", (), {"origin": type("P", (), {"x": x, "y": y})(),
                                "size": type("S", (), {"width": w, "height": h})()})()

    def boundingBox(self):
        return self.r


class _Line:
    def __init__(self, text, boxes):
        self.text, self.boxes, self.asked = text, boxes, []

    def topCandidates_(self, n):
        return [self]

    def string(self):
        return self.text

    def boundingBoxForRange_error_(self, span, error):
        self.asked.append(span)
        return self.boxes.get(span), None


def test_visions_boxes_are_turned_into_picture_pixels():
    line = _Line("Export PDF", {(0, 6): _Box(0.1, 0.8, 0.05, 0.02), (7, 3): _Box(0.16, 0.8, 0.03, 0.02)})
    words = ocr.vision_words([line], 1000, 500)
    assert [w for w, _, _ in words] == ["Export", "PDF"]
    x, y, w, h = words[0][1]
    assert (round(x), round(y), round(w), round(h)) == (100, 90, 50, 10)  # 0.8 from the bottom is 0.18 from the top
    assert len(ocr.phrases(words, ["export", "pdf"])) == 1


def test_visions_ranges_count_utf16_units():
    line = _Line("\U0001F4C1 Open", {})
    ocr.vision_words([line], 10, 10)
    assert line.asked == [(0, 2), (3, 4)]


class _DockSource:
    def __init__(self, frame):
        self.frame = frame

    def monitors(self):
        return [Monitor(0, 0, 0, 1440, 900, 1.0, True)]

    def dock_frame(self):
        return self.frame

    def dock_elements(self, area, timeout):
        return [ctl(0, "Safari", [400, 840, 50, 50])]


def test_the_dock_is_listed_like_the_taskbar():
    from backend.companion.platform import mac

    p = mac.MacPlatform(_DockSource([300, 830, 800, 70]))
    [dock] = p.shell_surfaces([0, 0, 1440, 900])
    assert dock["surface"] == "taskbar" and dock["title"] == "Dock"
    assert [c["name"] for c in p.snapshot(dock, [0, 0, 1440, 900])] == ["Safari"]
    assert mac.MacPlatform(_DockSource([300, 899, 800, 70])).shell_surfaces([0, 0, 1440, 900]) == []  # auto-hidden
    assert mac.MacPlatform(object()).shell_surfaces() == []  # a recorded source never reads the real Dock


@pytest.mark.parametrize("ident,name", [("btnExportPdf", "Export Pdf"), ("_NS:12", ""), ("NSToolbarItem", ""), ("", "")])
def test_an_unnamed_mac_button_is_named_from_its_identifier(ident, name):
    from backend.companion import ax

    assert ax._label({"AXIdentifier": ident}, "button") == name
    assert ax._label({"AXTitle": "Share", "AXIdentifier": ident}, "button") == "Share"
