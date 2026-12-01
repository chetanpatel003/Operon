"""The companion's answer protocol: parsing, validation and coordinates."""

from backend.companion import script, uia
from backend.companion.capture import Shot, scaled_size
from backend.companion.displays import Monitor


def parse_all(text: str, w: int = 1280, h: int = 720) -> list[dict]:
    p = script.ScriptParser(w, h)
    cmds = p.feed(text) + p.close()
    return [c.to_dict() for c in cmds]


def test_basic_answer_streamed_in_odd_chunks():
    src = 'say("That\'s the Export button.")\nring(1104, 18, 92, 34, "Export")\nnext(["Export as PDF", "What is Share?"])\n'
    p = script.ScriptParser(1280, 720)
    out = []
    for i in range(0, len(src), 7):  # arbitrary chunk boundaries
        out += p.feed(src[i:i + 7])
    out += p.close()
    assert [c.cmd for c in out] == ["say", "ring", "next"]
    assert out[0].args["text"] == "That's the Export button."
    assert out[1].args == {"x": 1104.0, "y": 18.0, "w": 92.0, "h": 34.0, "label": "Export"}
    assert out[2].args["items"] == ["Export as PDF", "What is Share?"]


def test_coordinates_are_clamped_and_normalised():
    out = parse_all('ring(1270, 700, 50, 50, "edge")\nbox(100, 100, -40, -20)\npoint(-5, 9999)')
    ring, box, point = out
    assert ring["x"] + ring["w"] <= 1280 and ring["y"] + ring["h"] <= 720
    assert box["x"] == 60 and box["y"] == 80 and box["w"] == 40 and box["h"] == 20
    assert point["x"] == 0 and point["y"] == 720


def test_unknown_or_unsafe_calls_are_dropped_not_spoken():
    p = script.ScriptParser(1280, 720)
    cmds = p.feed('__import__("os").system("calc")\nexec("x")\nring(a, b, c, d)\nsay(open("f").read())\n') + p.close()
    assert cmds == []
    assert len(p.dropped) == 4


def test_prose_becomes_speech_and_fences_are_ignored():
    out = parse_all('```\nSure! **The total** is $42. It is in cell B7.\n- Then press Enter\n```')
    assert [c["text"] for c in out] == ["Sure!", "The total is $42.", "It is in cell B7.", "Then press Enter"]


def test_js_literals_and_keyword_args():
    out = parse_all('card("Plan", ["one", "two"], x=null, y=null)\nstep(n=2, total=4)\nring(10, 10, 20, 20, label="OK")')
    assert out[0]["cmd"] == "card" and out[0]["lines"] == ["one", "two"] and "x" not in out[0]
    assert out[1] == {"cmd": "step", "n": 2, "total": 4}
    assert out[2]["label"] == "OK"


def test_next_accepts_pairs_and_caps_at_three():
    out = parse_all('next([["Practice", "Practice with me"], "Explain", "More", "Too many"])')
    assert out[0]["items"] == ["Practice", "Explain", "More"]


def test_guided_commands():
    out = parse_all('step(1, 3)\nsay("Open the File menu.")\ntarget(8, 30, 40, 22, "File")\nwait_for_user("Type a name")\ndone()')
    assert [c["cmd"] for c in out] == ["step", "say", "target", "wait_for_user", "done"]


def test_open_url_only_allows_http():
    assert parse_all('open_url("javascript:alert(1)")') == []
    assert parse_all('open_url("file:///C:/x")') == []
    assert parse_all('open_url("https://openrouter.ai/keys")')[0]["url"] == "https://openrouter.ai/keys"


def test_shot_coordinate_round_trip_on_scaled_secondary_display():
    mon = Monitor(index=1, x=1920, y=0, w=2880, h=1620, scale=1.5)
    w, h = scaled_size(mon.w, mon.h)
    assert (w, h) == (1280, 720)
    shot = Shot("", w, h, mon)
    px, py = shot.to_screen(640, 360)
    assert (px, py) == (1920 + 1440, 810)
    assert shot.to_shot(px, py) == (640, 360)


def test_snap_rules():
    # Model ring loosely around a button's label vs the real button box.
    assert uia.should_snap((100, 100, 60, 20), (95, 96, 80, 30))
    # Same spot but the "control" is a whole panel — don't snap to that.
    assert not uia.should_snap((100, 100, 60, 20), (0, 0, 900, 700))
    # Nowhere near each other.
    assert not uia.should_snap((100, 100, 60, 20), (600, 400, 60, 20))
