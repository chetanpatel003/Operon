"""Process the exact Operon wordmark image into a transparent asset, same
brightness->alpha technique as process_logo.py. Used as an <img> instead of
live text so the lettering is pixel-exact to the source, not a font guess.
"""

from pathlib import Path

from PIL import Image

SRC = Path(r"C:\Users\shahb\Downloads\Operon_Logo_2.png")
OUT = Path(__file__).resolve().parent.parent / "frontend" / "assets"
OUT.mkdir(parents=True, exist_ok=True)

NOISE_FLOOR = 10


def brightness_to_alpha(img: Image.Image) -> Image.Image:
    img = img.convert("RGBA")
    px = img.load()
    w, h = img.size
    for y in range(h):
        for x in range(w):
            r, g, b, _ = px[x, y]
            brightness = max(r, g, b)
            alpha = 0 if brightness < NOISE_FLOOR else brightness
            px[x, y] = (r, g, b, alpha)
    return img


img = Image.open(SRC)
print("source size:", img.size)
out = brightness_to_alpha(img)
bbox = out.getbbox()
if bbox:
    out = out.crop(bbox)
out.save(OUT / "wordmark.png")
print("wordmark size:", out.size)
