"""Process the real Oculiz logo (C:\\Users\\shahb\\Downloads\\Operon_Logo.png)
into themed assets: a transparent ring mark (for the animated header/empty
state glyph) and app icons, so it blends into any background instead of
sitting inside a visible black box.

Transparency is derived from pixel brightness (max channel) rather than a
hard color-key cutoff: pure black -> fully transparent, the glow's bright
core -> fully opaque, with a smooth falloff in between. This is exactly
right for a glowing mark rendered on black — the same trick as a
"screen"/"lighten" blend.
"""

from pathlib import Path

from PIL import Image

SRC = Path(r"C:\Users\shahb\Downloads\Operon_Logo.png")
OUT_FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "assets"
OUT_ICONS = Path(__file__).resolve().parent.parent / "src-tauri" / "icons"
OUT_FRONTEND.mkdir(parents=True, exist_ok=True)


NOISE_FLOOR = 10  # below this brightness, treat as pure black -> fully transparent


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
w, h = img.size
print("source size:", w, h)

# The ring mark occupies roughly the top ~62% of the square image (visually
# inspected); crop a square around it with a little breathing room.
ring_box = (0, 0, w, int(h * 0.62))
ring = img.crop(ring_box)
ring = brightness_to_alpha(ring)
# Trim to a tight square around the ring's actual content.
bbox = ring.getbbox()
if bbox:
    ring = ring.crop(bbox)
ring.save(OUT_FRONTEND / "logo-ring.png")
print("ring size:", ring.size)

# App icons: paste the ring (still with alpha) onto a transparent square
# canvas at standard sizes.
for size, name in [(32, "32x32.png"), (128, "128x128.png"), (256, "128x128@2x.png")]:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    resized = ring.resize((size, size), Image.LANCZOS)
    canvas.paste(resized, (0, 0), resized)
    canvas.save(OUT_ICONS / name)

icon_256 = ring.resize((256, 256), Image.LANCZOS)
icon_256.save(OUT_ICONS / "icon.png")
icon_256.save(OUT_ICONS / "icon.ico", sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])

print("done")
