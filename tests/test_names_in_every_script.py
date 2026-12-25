"""Bug 94: names in Hindi, Russian, Arabic, Thai, Chinese and every other script are told apart. They were reduced to
a-z and 0-9, so each was the same empty name. What Latin names matched stays as it was. Offline."""

from __future__ import annotations

import random
import re
import unicodedata
from types import SimpleNamespace

import pytest

from backend import same_name, skills
from backend.companion import escalate, guide_find, names, ocr, officefiles, script
from backend.companion.autopilot import scope
from backend.companion.autopilot.desktop import driver as drv
from backend.companion.engine import entry, learned, loop, routines
from backend.companion.platform import appfind, fingerprint, shared

# (a name, another name of the same script, the first one's words)
PAIRS = [("हटाएं", "सहेजें", ["हटाएं"]), ("नई फ़ाइल", "नया फ़ोल्डर", ["नई", "फ़ाइल"]), ("Удалить", "Сохранить", ["удалить"]),
         ("保存", "削除", ["保存"]), ("حذف", "حفظ", ["حذف"]), ("ลบไฟล์", "บันทึก", ["ลบไฟล์"]), ("삭제", "저장", ["삭제"]),
         ("Διαγραφή", "Αποθήκευση", ["διαγραφή"]), ("நீக்கு", "சேமி", ["நீக்கு"])]
IDS = ["hi", "hi2", "ru", "zh", "ar", "th", "ko", "el", "ta"]
two = pytest.mark.parametrize("a,b,_w", PAIRS, ids=IDS)


def ctl(name, x=0, i=0, kind="button"):
    return {"kind": kind, "name": name, "rect": [x, 0, 80, 24], "path": ["App", f"{kind}:{i}"], "enabled": True}


@pytest.mark.parametrize("a,b,w", PAIRS, ids=IDS)
def test_the_words_of_a_name(a, b, w):
    w = [unicodedata.normalize("NFC", x) for x in w]
    assert same_name.words(a) == same_name.words(unicodedata.normalize("NFD", a)) == same_name.words(f" {a}… ✕") == w
    assert same_name.letters(a) == "".join(w) != same_name.letters(b)


@two
def test_controls_are_told_apart_by_name(a, b, _w):
    assert fingerprint.name_score(a, a) == 1.0 and fingerprint.name_score(a, b) < drv.NAME_MIN
    assert fingerprint.name_score(a, "Delete") < drv.NAME_MIN and fingerprint.name_score(a, "") == 0.0
    # its place is now another control's: the name finds it
    fp = fingerprint.fingerprint(ctl(a, i=0))
    hit = fingerprint.find(fp, [ctl(b, i=0), ctl(a, x=100, i=1)])
    assert hit and hit[0]["name"] == a
    assert not drv._stable(a) == drv._stable(b) and drv._stable(a + "  12:30") == drv._stable(a)


@two
def test_the_control_the_words_mean(a, b, _w):
    both = [ctl(b), ctl(a, x=100, i=1)]
    assert script.match_control(a, dict(enumerate(both)))["name"] == a
    assert skills.match_control({"target": {"name": a, "kind": "button"}}, both)["name"] == a
    assert guide_find.plan_step_control(f"Click “{a}”", both)["name"] == a
    line, note = loop.named_ref(f'click @1 "{a}"', _obs(both))
    assert line == "click @2" and note == ""  # @1 is the other one


def _obs(controls):
    cs = [SimpleNamespace(ref=i + 1, name=c["name"], hidden=False) for i, c in enumerate(controls)]
    return SimpleNamespace(controls=cs, control=lambda n: next((c for c in cs if c.ref == n), None))


@two
def test_what_the_question_is_about_is_kept_and_read_on_the_picture(a, b, _w):
    many = [ctl(b, i=i) for i in range(9)] + [ctl(a, i=9)]
    if len(a.split()[0]) > 2:
        assert a in [c["name"] for c in shared.prioritise(many, a, 4)]
    seen = [(w, (i * 50, 0, 45, 20), 0) for i, w in enumerate(a.split())]
    assert len(ocr.phrases(seen, ocr._words_of(a))) == (1 if len(a) > 1 else 0)
    assert ocr.phrases(seen, ocr._words_of(b)) == []


@two
def test_apps_files_columns_and_saved_names(a, b, _w):
    assert scope.app_said(a, f"open {a}") and not scope.app_said(a, f"open {b}") and not scope.app_said("VK " + a, "vk")
    assert names.loose_match(f"{a} 2026.pdf", names.pattern_terms(f"*{a}*.pdf")[0])
    assert not names.loose_match(f"{b} 2026.pdf", names.pattern_terms(f"*{a}*.pdf")[0])
    assert officefiles.match_column(["Date", b, a], a) == 2 and officefiles.match_column(["Date", b], a) is None
    assert appfind._norm(a + ".exe") == same_name.letters(a) != appfind._norm(b)
    assert routines.slug(a) and routines.slug(a) != routines.slug(b)
    assert learned._file(a) != learned._file(b)


def test_an_apps_window_is_found_by_its_process_in_any_script():
    w = {"hwnd": 2, "pid": 8, "process": "Яндекс.Музыка", "app": "", "title": "Плейлист"}
    other = {"hwnd": 3, "pid": 9, "process": "Телеграм", "app": "", "title": "Чаты"}
    assert entry.app_window([other, w], "Яндекс") is w


def test_what_is_at_the_point_is_the_control_or_not():
    want = dict(ctl("Удалить"), rect=[0, 0, 80, 24])
    assert not escalate._is_the_control(dict(ctl("Сохранить"), rect=[0, 0, 80, 24]), want, False)
    assert escalate._is_the_control(dict(ctl("Удалить"), rect=[0, 0, 80, 24]), want, False)


def test_a_long_name_fits_any_disk():
    assert len((same_name.file_name("𑀅" * 200, 80) + ".json").encode()) <= 255


# -- Latin names: as before --------------------------------------------------------------------------------------------
def test_latin_names_are_read_as_they_were():
    old = lambda n: re.sub(r"[^a-z0-9]+", " ", n.lower()).strip()  # noqa: E731
    old_letters = lambda n: re.sub(r"[^a-z0-9]", "", same_name.fold(re.sub(r"[^\w\s]", "", same_name.visible(n))))  # noqa: E731
    odd = [c for r in ((0x20, 0x370), (0x1E00, 0x1F00), (0x2000, 0x2100), (0x2190, 0x2C00), (0xFF01, 0xFF5F))
           for c in map(chr, range(*r))] + ["\u200b", "\u200d", "\ufe0f", "😀", "™"]
    odd.remove("µ")  # the micro sign is a Greek letter
    rnd = random.Random(94)
    for _ in range(30000):
        n = "".join(rnd.choice(odd if rnd.random() < .4 else "abcXYZ 09-") for _ in range(8))
        assert " ".join(same_name.words(n)) == old(n) and same_name.letters(n) == old_letters(n), repr(n)


@pytest.mark.parametrize("a,b,score", [("Café", "Cafe", 0.85), ("Save", "Save As", 0.85), ("", "", 0.5), ("Save", "", 0.0)])
def test_latin_scores_stay(a, b, score):
    assert fingerprint.name_score(a, b) >= score and (score or not fingerprint.name_score(a, b))
