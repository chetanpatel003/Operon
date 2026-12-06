"""Windows wallpaper undo: the picture it puts back is the real source, not Windows' copy.

Windows copies a chosen picture over %APPDATA%\\Microsoft\\Windows\\Themes\\TranscodedWallpaper
(and rewrites that file on every slideshow tick). The recipe used to remember that path, so
"undo that" pointed at a file that by then held the NEW picture. It now remembers the newest
entry of Windows' wallpaper history, which is the real file.
"""

from backend.companion.platform import recipes


def test_a_transcoded_copy_is_replaced_by_the_real_source(tmp_path):
    src = tmp_path / "interstellar_1.jpg"
    src.write_bytes(b"jpg")
    copy = r"C:\Users\me\AppData\Roaming\Microsoft\Windows\Themes\TranscodedWallpaper"
    assert recipes.real_wallpaper(copy, str(src)) == str(src)


def test_a_real_picture_is_kept_as_it_is(tmp_path):
    src = tmp_path / "a.jpg"
    src.write_bytes(b"x")
    other = tmp_path / "b.jpg"
    other.write_bytes(b"y")
    assert recipes.real_wallpaper(str(other), str(src)) == str(other)


def test_without_a_usable_history_the_current_path_stays(tmp_path):
    copy = r"C:\x\Themes\TranscodedWallpaper"
    assert recipes.real_wallpaper(copy, "") == copy
    assert recipes.real_wallpaper(copy, str(tmp_path / "gone.jpg")) == copy  # the history file is missing
