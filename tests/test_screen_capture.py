"""backend/screen.py — Guide-mode capture of the display under the cursor.

Guide mode attaches one screenshot to each message the user sends. It must
be the screen they're actually working on (the one the mouse is on, not
always the primary display), sized like every other Oculiz capture, and it
must fail soft: no permission or a failed grab returns no image rather than
raising, so the message still goes through with a visible notice.
"""

import base64
import io

from PIL import Image

from backend import screen


class FakeGrab:
    def __init__(self, size=(3840, 2160), raises=False):
        self.size = size
        self.raises = raises
        self.calls = []

    def __call__(self, bbox=None, all_screens=False):
        self.calls.append({"bbox": bbox, "all_screens": all_screens})
        if self.raises:
            raise OSError("display asleep")
        return Image.new("RGB", self.size, "white")


def _decode(b64):
    return Image.open(io.BytesIO(base64.b64decode(b64)))


def _setup(monkeypatch, grab, bbox):
    monkeypatch.setattr(screen, "capture_permitted", lambda: True)
    monkeypatch.setattr(screen.ImageGrab, "grab", grab)
    monkeypatch.setattr(screen, "cursor_display_bbox", lambda: bbox)
    monkeypatch.setattr(screen, "_frontmost_label", lambda: "Numbers")


def test_capture_for_guide_uses_cursor_display_bbox(monkeypatch):
    grab = FakeGrab()
    _setup(monkeypatch, grab, (1440, 0, 3360, 1080))

    image_b64, label = screen.capture_for_guide()

    assert grab.calls[0]["bbox"] == (1440, 0, 3360, 1080)
    img = _decode(image_b64)
    assert img.format == "JPEG"
    assert max(img.size) == screen.MAX_LONG_EDGE
    assert label == "Numbers"


def test_capture_for_guide_falls_back_to_full_screen_when_bbox_unknown(monkeypatch):
    grab = FakeGrab(size=(1280, 800))
    _setup(monkeypatch, grab, None)

    image_b64, _ = screen.capture_for_guide()

    assert grab.calls[0]["bbox"] is None
    assert _decode(image_b64).size == (1280, 800)  # small screens are not upscaled


def test_capture_for_guide_returns_none_when_not_permitted(monkeypatch):
    grab = FakeGrab()
    _setup(monkeypatch, grab, None)
    monkeypatch.setattr(screen, "capture_permitted", lambda: False)

    assert screen.capture_for_guide() == (None, "")
    assert grab.calls == []


def test_capture_for_guide_returns_none_when_grab_raises(monkeypatch):
    _setup(monkeypatch, FakeGrab(raises=True), (0, 0, 1920, 1080))

    assert screen.capture_for_guide() == (None, "")


def test_cursor_display_bbox_never_raises():
    # Real platform call: whatever this machine is, it must return a 4-tuple
    # of ints or None — never raise into the request handler.
    bbox = screen.cursor_display_bbox()
    assert bbox is None or (len(bbox) == 4 and all(isinstance(v, int) for v in bbox))
