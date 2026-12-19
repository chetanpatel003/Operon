"""platform/office_live.py: `office` statements in the user's open document, on stand-ins for Office's objects (the real
apps are only used live). What may run, what never may, and taking it all back."""

from __future__ import annotations

import pytest

from backend.companion.engine.loop import DONE, FAILED, Engine
from backend.companion.engine import modes
from backend.companion.engine.modes import Mode
from backend.companion.engine.nowindow import NoWindow
from backend.companion.engine.planner import ScriptedPlanner
from backend.companion.platform import office_live as L


class Obj:
    """A stand-in for a COM object: its kind, its members, and (for a collection) its items."""
    _oleobj_ = True

    def __init__(self, kind, items=None, **members):
        self.__dict__.update(members)
        self._kind, self._items = kind, items

    @property
    def Count(self):
        return len(self._items)

    def __call__(self, i):
        return self._items[i - 1] if isinstance(i, int) else next(x for x in self._items if x.Name == i)


def shape(name, text="", size=20):
    font = Obj("Font", Size=size, Color=Obj("ColorFormat", RGB=0, Type=1))
    return Obj("Shape", Name=name, Left=10.0, HasTextFrame=-1 if text else 0,
               TextFrame=Obj("TextFrame", TextRange=Obj("TextRange", Text=text, Font=font)))


class Shapes(Obj):
    def AddTextbox(self, orient, left, top, width, height):
        s = shape("TextBox", "x")
        s.Left = left
        s.Delete = lambda: self._items.remove(s)
        self._items.append(s)
        return s

    def AddPicture(self, path):
        raise AssertionError("never reached")


def deck():
    slides = []
    for n in range(3):
        s = Obj("Slide", Shapes=Shapes("Shapes", [shape("Title", f"Lumora {n}"), shape("Line")]),
                SlideShowTransition=Obj("SlideShowTransition", EntryEffect=0, Duration=1.0))
        s.Delete = lambda s=s: slides.remove(s)
        slides.append(s)
    d = Obj("Presentation", Slides=Obj("Slides", slides), Application=Obj("Application", Quit=lambda: 1 / 0))
    d.SaveAs = lambda p: 1 / 0
    return d


class Doc(L._Doc):
    def __init__(self, obj, kind="powerpoint"):
        self.obj, self.kind, self.sheet = obj, kind, ""

    def kind_name(self, o):
        return o._kind

    def constant(self, name):
        return {"ppeffectfadesmoothly": 3849}.get(name.lower())

    def arg_names(self, obj, member):
        return ["Orientation", "Left", "Top", "Width", "Height"]

    def missing(self):
        return None

    def root(self, name):
        return self.obj if name.lower() == "activepresentation" else getattr(self.obj, name)


@pytest.fixture
def run():
    return L.Runner(Doc(deck()), "make it nicer")


def test_a_change_on_every_slide_and_all_of_it_taken_back(run):
    d = run.doc.obj
    run.run("each s in Slides: s.SlideShowTransition.EntryEffect = ppEffectFadeSmoothly; s.SlideShowTransition.Duration = 0.7")
    assert [s.SlideShowTransition.EntryEffect for s in d.Slides._items] == [3849] * 3
    run.run('t = Slides(1).Shapes.AddTextbox(1, Left:=40, Top:=5, Width:=9, Height:=9); t.Name = "Note"')
    run.run('t.TextFrame.TextRange.Text = "Quarkle" & " " & 3')
    made = d.Slides(1).Shapes("Note")
    assert made.Left == 40 and made.TextFrame.TextRange.Text == "Quarkle 3"
    assert run.undo() and not run.native
    assert [s.SlideShowTransition.EntryEffect for s in d.Slides._items] == [0] * 3
    assert [s.SlideShowTransition.Duration for s in d.Slides._items] == [1.0] * 3
    assert len(d.Slides(1).Shapes._items) == 2


def test_a_test_picks_which_ones(run):
    run.run("each p in Slides(1).Shapes if p.HasTextFrame and p.TextFrame.TextRange.Font.Size < 30: p.Left = 99")
    assert [p.Left for p in run.doc.obj.Slides(1).Shapes._items] == [99, 10.0]


def test_show_reads(run):
    assert run.run("show Slides(2).Shapes(1).TextFrame.TextRange.Text") == ["Lumora 1"]


@pytest.mark.parametrize("line", [
    "Application.Quit()", "ActivePresentation.Application.Quit()", 'ActivePresentation.SaveAs("x.pptx")',
    'Slides(1).Shapes.AddPicture("C:/a.png")', 'Slides(1).Export("x")', "ActivePresentation.VBProject", 'Slides(1).Parent.x()',
    "Slides(1).Select()", "Slides(1).Shapes(1).Copy()", "Slides(1).__class__", '__import__("os").system("x")', "(lambda: 1)()",
    "[x for x in Slides]", 'open("x")', 'eval("1")', "Slides(1).Delete()", "import os", "del Slides", "Slides = 3"])
def test_what_never_runs(run, line):
    before = len(run.doc.obj.Slides._items)
    with pytest.raises(L.LiveError):
        run.run(line)
    assert len(run.doc.obj.Slides._items) == before and run.changes == 0


def test_an_object_of_an_unknown_kind_is_never_reached(run):
    run.doc.obj.Widget = Obj("SharedWorkspace", Anything=1)
    with pytest.raises(L.LiveError):
        run.run("ActivePresentation.Widget.Anything = 2")


def test_deleting_needs_the_users_words():
    d = deck()
    L.Runner(Doc(d), "remove the last slide").run("Slides(3).Delete()")
    assert len(d.Slides._items) == 2


@pytest.mark.parametrize("formula, ok", [
    ("=SUM(A1:A9)", True), ("=Table1[Price]*2", True), ('=WEBSERVICE("http://x.example/")', False),
    ("=[Other.xlsx]Sheet1!A1", False), ("=cmd|'/c calc'!A0", False), ('=HYPERLINK("http://x.example")', False),
    ("=IMAGE(A1)", False), ("a note about http://x.example", True)])
def test_a_formula_stays_in_the_workbook(formula, ok):
    cell = Obj("Range", Formula="", Count=1)
    r = L.Runner(Doc(Obj("Workbook", Cell=cell), "excel"), "add it")
    if ok:
        r.run(f"Cell.Formula = {formula!r}")
        assert cell.Formula == formula
    else:
        with pytest.raises(L.LiveError):
            r.run(f"Cell.Formula = {formula!r}")
        assert cell.Formula == ""


# -- in the engine ---------------------------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _hands():
    """The user let Oculiz act."""
    modes.set_consent(Mode.DRIVE, True)
    modes.set_mode(Mode.DRIVE)


class Office:
    name, app = "Lumora deck.pptx", "PowerPoint"

    def __init__(self, bad=()):
        self.changes, self.lines, self.bad = 0, [], list(bad)

    async def context(self):
        return f"THE USER'S OPEN POWERPOINT FILE ({self.changes} changes)"

    async def run(self, line):
        self.lines.append(line)
        if line in self.bad:
            return [], "there is no Slide 9"
        self.changes += 1
        return [], ""


class Host:
    async def say(self, text):
        pass


def engine(office, replies, goal="add a fade to my slides"):
    return Engine(goal=goal, driver=NoWindow(), planner=ScriptedPlanner(replies), host=Host(), mode=Mode.DRIVE, office=office,
                  actor=object())


async def test_edits_and_done_in_one_reply_with_no_look_at_the_screen():
    o = Office()
    e = engine(o, ['office each s in Slides: s.X = 1\noffice ActiveSlide.Y = 2\ndone "Added Fade to every slide."\n'])
    res = await e.run()
    assert (res.outcome, res.line) == (DONE, "Added Fade to every slide.")
    assert o.lines == ["each s in Slides: s.X = 1", "ActiveSlide.Y = 2"] and len(e.planner.requests) == 1
    assert "OPEN POWERPOINT FILE" in e.planner.requests[0].context


async def test_a_line_that_fails_is_told_to_the_planner_and_not_repeated():
    o = Office(bad=["Slides(9).X = 1"])
    e = engine(o, ['office Slides(1).X = 1\noffice Slides(9).X = 1\noffice never.reached = 1\n', 'done "Done."\n'])
    res = await e.run()
    assert res.outcome == DONE and "never.reached = 1" not in o.lines
    assert "there is no Slide 9" in e.planner.requests[1].history and "is done: never write those again" in e.planner.requests[1].history


async def test_it_gives_up_after_many_failures():
    o = Office(bad=["x = 1"])
    res = await engine(o, ["office x = 1\n"] * 9).run()
    assert res.outcome == FAILED and len(o.lines) <= 6


async def test_without_a_document_an_office_line_is_refused():
    e = engine(None, ["office x = 1\n", 'done "Open it first."\n'])
    res = await e.run()
    assert res.line == "Open it first." and "NO OFFICE DOCUMENT" in e.planner.requests[1].history


@pytest.mark.parametrize("line", ["ActiveWindow.View.GotoSlide(3)", "ActivePresentation.Windows(1).View.GotoSlide(3)",
                                  "Slides(3).Select()"])
def test_what_only_the_window_has_is_out_of_reach_for_the_screen(run, line):
    """Live, 19 Dec: "go to slide 3": the view is the window's, not the document's."""
    with pytest.raises(L.OutOfReach) as e:
        run.run(line)
    assert str(e.value).startswith(L.SCREEN_ONLY) and run.changes == 0


@pytest.mark.parametrize("line", ['ActivePresentation.SaveAs("x.pptx")', "Application.Quit()", "ActivePresentation.VBProject",
                                  "Nothing.X = 1"])
def test_a_safety_refusal_or_a_mistake_is_never_sent_to_the_screen(run, line):
    with pytest.raises(L.LiveError) as e:
        run.run(line)
    assert not isinstance(e.value, L.OutOfReach)


async def test_a_line_only_the_window_can_do_switches_to_the_screen_in_code():
    """The engine switches, not the model (it told the user to click slide 3 themselves)."""
    from backend.companion.engine import loop

    class WindowOnly(Office):
        async def run(self, line):
            self.lines.append(line)
            return [], L.SCREEN_ONLY + "ActiveWindow is the app's window, not the document"

    e = engine(WindowOnly(), ["office ActiveWindow.View.GotoSlide(3)\n", 'done "Here."\n'], goal="go to slide 3")
    went = []

    async def to_the_screen(why):
        went.append(why)
        raise loop._Finish(e._result(DONE, "on the screen"))

    e._to_the_screen = to_the_screen
    res = await e.run()
    assert went == ["office_out_of_reach"] and res.line == "on the screen"
    assert any("CAN'T DO THIS" in a for a in e._answers)


def test_a_request_naming_an_office_app_never_gets_another_apps_document(monkeypatch):
    """Live, 19 Dec: "open a new word document and write..." with the EV deck in front was worked against PowerPoint."""
    from backend.companion.platform import office as office_mod
    from backend.companion.platform import office_live

    deck, sheet = r"C:\\u\\EV deck test.pptx", r"C:\\u\\Sales test.xlsx"

    class D:
        front_doc = deck

        def documents(self):
            return [deck, sheet]

        def front(self):
            return self.front_doc

    monkeypatch.setattr(office_live, "available", lambda: True)
    monkeypatch.setattr(office_mod, "driver", lambda: D())
    assert office_live.pick("open a new word document and write a note", deck) == ""
    assert office_live.pick("make the title bold", "") == deck  # the one in front
    assert office_live.pick("make the document title bigger", "") == deck  # "document" names no app
    assert office_live.pick("add a slide to the powerpoint", "") == deck
    assert office_live.pick("total the sales column in excel", deck) == sheet
    D.front_doc = ""
    assert office_live.pick("put this in a word document", deck) == ""
    assert office_live.pick("add a slide", deck) == deck  # carrying on, no app named
