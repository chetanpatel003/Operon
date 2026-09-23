"""Generate Oculiz's app icon set for the Tauri bundle: a simple dark
rounded square with a violet dot, matching the overlay UI's brand mark.
Run once from the venv: python scripts/make_icons.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "src-tauri" / "icons"
OUT.mkdir(parents=True, exist_ok=True)

BG = (23, 24, 29, 255)       # --bg
ACCENT = (124, 92, 255, 255)  # --accent


def make(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    radius = size * 0.22
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=BG)
    dot_r = size * 0.19
    cx = cy = size * 0.5
    d.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=ACCENT)
    return img


sizes = {
    "32x32.png": 32,
    "128x128.png": 128,
    "128x128@2x.png": 256,
}
for name, size in sizes.items():
    make(size).save(OUT / name)

ico_sizes = [16, 32, 48, 64, 128, 256]
make(256).save(OUT / "icon.ico", sizes=[(s, s) for s in ico_sizes])
make(256).save(OUT / "icon.png")

print("Icons written to", OUT)
