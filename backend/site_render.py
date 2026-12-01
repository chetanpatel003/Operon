"""Websites: site content (JSON) + a template style -> one complete, self-contained
multi-page website (Home, the offer page, About, Contact) with images, motion
and a mobile menu. The AI writes the content; this file does the design.

Content shape (all fields optional, sensible fallbacks everywhere):
  brand, tagline, cta, nav: {offer: "Services"},
  hero: {eyebrow, title, sub, primary, secondary},
  stats: [[value, label], ...],
  features: {title, sub, items: [{title, text, icon}]},
  showcase: {title, sub, items: [{title, text, tag}]},       (3, each gets a picture)
  steps: {title, items: [{title, text}]},
  about: {title, text, points: [...]},
  team: [{name, role, bio}],
  pricing: {title, sub, plans: [{name, price, period, features: [...], hot}]},
  testimonials: [{quote, name, role}],
  faq: [{q, a}],
  contact: {title, text, email, phone, address, hours: [...]},
  images: {hero, about, showcase: [..3]}                       (picture prompts)
"""

from __future__ import annotations

import base64
import html as _html
import re

# ---- the ten styles (ids match frontend/templates.js WEBSITES)
STYLES: dict[str, dict] = {
    "tempo": dict(head="Bricolage Grotesque", body="Figtree", bg="#F4F1EC", fg="#111111", acc="#2F5BFF", alt="#FF6B35",
                  hero="split", radius=24, btn=999, weight=800, track="-0.035em", marquee=True),
    "voltage": dict(head="Space Grotesk", body="DM Sans", bg="#0B0B0B", fg="#F5F5F0", acc="#D4FF3A", alt="#B6A4FF",
                    hero="overlay", radius=10, btn=10, weight=700, track="-0.04em", marquee=True),
    "ashford": dict(head="Libre Baskerville", body="Source Sans 3", bg="#F6F3EE", fg="#13233A", acc="#B08D57", alt="#1F3550",
                    hero="editorial", radius=2, btn=2, weight=700, track="-0.01em"),
    "ember": dict(head="Fraunces", body="Inter", bg="#FBF4EA", fg="#2B1A12", acc="#C8643B", alt="#6B8F5E",
                  hero="split", radius=20, btn=999, weight=600, track="-0.02em"),
    "stillwell": dict(head="Cormorant Garamond", body="Jost", bg="#F3F5F1", fg="#24352E", acc="#5E8C76", alt="#E7DCCB",
                      hero="arch", radius=28, btn=999, weight=500, track="0", scale=1.12),
    "northwind": dict(head="Inter", body="Inter", bg="#FFFFFF", fg="#0B1220", acc="#4F46E5", alt="#22C55E",
                      hero="center", radius=16, btn=10, weight=800, track="-0.04em"),
    "folio": dict(head="Playfair Display", body="Karla", bg="#FAFAF7", fg="#111111", acc="#E4572E", alt="#DADAD3",
                  hero="editorial", radius=0, btn=0, weight=700, track="-0.02em"),
    "jubilee": dict(head="Great Vibes", body="Lora", bg="#FFF8F1", fg="#5A1E2B", acc="#B8862F", alt="#F3C9C3",
                    hero="overlay", radius=18, btn=999, weight=400, track="0", script=True, scale=1.35),
    "summit": dict(head="Oswald", body="Manrope", bg="#0E0E10", fg="#FFFFFF", acc="#FF3B3B", alt="#FFB800",
                   hero="overlay", radius=6, btn=4, weight=700, track="0.01em", upper=True, marquee=True),
    "haven": dict(head="Manrope", body="Manrope", bg="#F7F9FB", fg="#0F2A3D", acc="#1E88E5", alt="#E3EEF7",
                  hero="split", radius=20, btn=12, weight=800, track="-0.03em"),
}

# Art direction per style: the art palette (dark, accent, accent 2, light) and
# the in-app art for each picture slot (used whenever there's no AI photo).
ART = {
    "tempo": (["#111111", "#2F5BFF", "#FF6B35", "#F4F1EC"], {"hero": ("orbs", 3), "about": ("bauhaus", 4), "show": [("ribbons", 2), ("phone", 5), ("bauhaus", 9)]}),
    "voltage": (["#0B0B0B", "#D4FF3A", "#B6A4FF", "#F5F5F0"], {"hero": ("rings", 2), "about": ("blocks", 3), "show": [("mesh", 4), ("orbs", 6), ("ribbons", 7)]}),
    "ashford": (["#13233A", "#B08D57", "#2E4A6B", "#F6F3EE"], {"hero": ("landscape", 8), "about": ("ribbons", 3), "show": [("orbs", 2), ("blocks", 5), ("landscape", 3)]}),
    "ember": (["#2B1A12", "#C8643B", "#6B8F5E", "#FBF4EA"], {"hero": ("arches", 2), "about": ("botanical", 4), "show": [("bauhaus", 6), ("orbs", 2), ("arches", 7)]}),
    "stillwell": (["#24352E", "#E9B78C", "#7FAF98", "#E7DCCB"], {"hero": ("landscape", 4), "about": ("botanical", 2), "show": [("mesh", 3), ("arches", 5), ("landscape", 9)]}),
    "northwind": (["#0B1220", "#4F46E5", "#22C55E", "#FFFFFF"], {"hero": ("dashboard", 3), "about": ("blocks", 2), "show": [("dashboard", 7), ("phone", 4), ("rings", 3)]}),
    "folio": (["#111111", "#E4572E", "#3D5AFE", "#FAFAF7"], {"hero": ("bauhaus", 5), "about": ("orbs", 4), "show": [("phone", 2), ("booking", 3), ("landscape", 6)]}),
    "jubilee": (["#5A1E2B", "#D4A64A", "#E9A9A0", "#FFF8F1"], {"hero": ("landscape", 11), "about": ("arches", 3), "show": [("botanical", 5), ("landscape", 2), ("confetti", 4)]}),
    "summit": (["#0E0E10", "#FF3B3B", "#FFB800", "#FFFFFF"], {"hero": ("ribbons", 5), "about": ("blocks", 6), "show": [("rings", 4), ("orbs", 3), ("mesh", 8)]}),
    "haven": (["#0F2A3D", "#1E88E5", "#4DD0B5", "#F7F9FB"], {"hero": ("booking", 2), "about": ("orbs", 5), "show": [("mesh", 6), ("phone", 3), ("bauhaus", 2)]}),
}
SLOT_SIZE = {"hero": (1600, 1100), "about": (900, 1100), "show": (960, 720)}


def art_src(style_id: str, slot: str, i: int = 0, embed: bool = False) -> str:
    """The in-app art for a picture slot: an /api/studio/art URL (previews) or
    an embedded image (saved sites, so they work as one file)."""
    from . import art

    pal, plan = ART.get(style_id) or ART["northwind"]
    kind, seed = plan["show"][i % 3] if slot == "show" else plan[slot]
    w, h = SLOT_SIZE[slot]
    if style_id in ("voltage", "jubilee", "summit") and slot == "hero":
        w, h = 1800, 1100
    if embed:
        return "data:image/webp;base64," + base64.b64encode(art.webp(kind, tuple(pal), w, h, seed, 78)).decode()
    return f"/api/studio/art?style={kind}&p={'-'.join(c.lstrip('#') for c in pal)}&w={w}&h={h}&seed={seed}"


def fill_art(images: dict | None, style_id: str, embed: bool) -> dict:
    """Every picture slot filled: the AI photo when there is one, otherwise art."""
    img = dict(images or {})
    img["hero"] = img.get("hero") or art_src(style_id, "hero", embed=embed)
    img["about"] = img.get("about") or art_src(style_id, "about", embed=embed)
    show = list(img.get("showcase") or [])
    img["showcase"] = [(show[i] if i < len(show) and show[i] else art_src(style_id, "show", i, embed)) for i in range(3)]
    return img


ICONS = {
    "spark": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
    "bolt": '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "heart": '<path d="M12 20s-7-4.4-7-10a4 4 0 017-2.6A4 4 0 0119 10c0 5.6-7 10-7 10z"/>',
    "star": '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "chart": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "leaf": '<path d="M5 19c0-9 6-14 15-14 0 9-5 15-14 15"/><path d="M5 19l7-7"/>',
    "chat": '<path d="M4 5h16v11H8l-4 4z"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.5-4 3-6 6.5-6s6 2 6.5 6"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14c3 0 5 1.8 5.5 5"/>',
    "cup": '<path d="M4 8h13v5a6 6 0 01-6 6h-1a6 6 0 01-6-6z"/><path d="M17 10h2a2 2 0 010 4h-2M8 3v2M12 3v2"/>',
    "home": '<path d="M3 11l9-7 9 7v9H3z"/><path d="M9 20v-6h6v6"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
}


def esc(v) -> str:
    return _html.escape(str(v if v is not None else ""), quote=True)


def _rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(h: str) -> float:
    r, g, b = _rgb(h)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def _on(h: str) -> str:
    return "#0B0B0B" if _lum(h) > 0.6 else "#FFFFFF"


def _list(v, n: int) -> list:
    return [x for x in (v if isinstance(v, list) else []) if x][:n]


def _d(v) -> dict:
    return v if isinstance(v, dict) else {}


def icon(name: str) -> str:
    return f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{ICONS.get(str(name), ICONS["spark"])}</svg>'


def _img(src: str | None, alt: str, cls: str = "", hue: int = 0) -> str:
    if src:
        return f'<img class="{cls}" src="{esc(src)}" alt="{esc(alt)}" loading="lazy" decoding="async">'
    return f'<div class="{cls} ph" style="--h:{hue}" role="img" aria-label="{esc(alt)}"></div>'


def to_data_uri(data: bytes, max_w: int = 1400) -> str:
    """A generated picture, resized and embedded so the site works as one file."""
    from io import BytesIO

    from PIL import Image

    im = Image.open(BytesIO(data)).convert("RGB")
    if im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
    buf = BytesIO()
    im.save(buf, "WEBP", quality=74, method=5)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


# ---- page pieces
def _hero(c: dict, st: dict, img: dict) -> str:
    h = _d(c.get("hero"))
    title = h.get("title") or c.get("tagline") or c.get("brand") or "Welcome"
    eyebrow = f'<span class="eyebrow">{esc(h.get("eyebrow"))}</span>' if h.get("eyebrow") else ""
    btns = (f'<div class="btns"><a class="btn" href="#/contact">{esc(h.get("primary") or c.get("cta") or "Get in touch")}</a>'
            f'<a class="btn ghost" href="#/offer">{esc(h.get("secondary") or "Learn more")}</a></div>')
    text = f'{eyebrow}<h1 class="display">{esc(title)}</h1><p class="lead">{esc(h.get("sub"))}</p>{btns}'
    stats = _list(c.get("stats"), 4)
    chip = ""
    if stats and isinstance(stats[0], (list, tuple)) and len(stats[0]) >= 2:
        chip = f'<div class="float-card"><b>{esc(stats[0][0])}</b><span>{esc(stats[0][1])}</span></div>'
    kind = st["hero"]
    pic = img.get("hero")
    if kind == "overlay":
        return (f'<section class="hero hero-overlay">{_img(pic, title, "hero-bg", 20)}<div class="hero-shade"></div>'
                f'<div class="wrap hero-in reveal">{text}</div></section>')
    if kind == "center":
        return (f'<section class="hero hero-center"><div class="wrap narrow reveal">{text}</div>'
                f'<div class="wrap"><div class="hero-frame reveal">{_img(pic, title, "", 220)}{chip}</div></div></section>')
    if kind == "arch":
        return (f'<section class="hero hero-split hero-arch"><div class="wrap grid2"><div class="reveal">{text}</div>'
                f'<div class="arch reveal">{_img(pic, title, "", 140)}</div></div></section>')
    if kind == "editorial":
        return (f'<section class="hero hero-editorial"><div class="wrap"><div class="ed-grid"><div class="reveal">{text}</div>'
                f'<div class="ed-pic reveal">{_img(pic, title, "", 30)}</div></div></div></section>')
    return (f'<section class="hero hero-split"><div class="wrap grid2"><div class="reveal">{text}</div>'
            f'<div class="split-pic reveal">{_img(pic, title, "", 200)}{chip}</div></div></section>')


def _stats(c: dict, st: dict) -> str:
    stats = [s for s in _list(c.get("stats"), 4) if isinstance(s, (list, tuple)) and len(s) >= 2]
    if not stats:
        return ""
    if st.get("marquee"):
        row = "".join(f'<span><b>{esc(v)}</b> {esc(l)}</span><i>✦</i>' for v, l in stats)
        return f'<section class="marquee" aria-label="Highlights"><div class="mq-track">{row * 4}</div></section>'
    cells = "".join(f'<div class="stat reveal"><b>{esc(v)}</b><span>{esc(l)}</span></div>' for v, l in stats)
    return f'<section class="band"><div class="wrap stats">{cells}</div></section>'


def _features(c: dict, n: int = 6, head: bool = True) -> str:
    f = _d(c.get("features"))
    items = [x for x in _list(f.get("items"), n) if isinstance(x, dict)]
    if not items:
        return ""
    cards = "".join(f'<div class="card feat reveal" style="--d:{i * 70}ms"><span class="ico">{icon(x.get("icon"))}</span>'
                    f'<h3>{esc(x.get("title"))}</h3><p>{esc(x.get("text"))}</p></div>' for i, x in enumerate(items))
    top = (f'<div class="sec-head reveal"><h2>{esc(f.get("title") or "What we do")}</h2><p>{esc(f.get("sub"))}</p></div>'
           if head else "")
    return f'<section class="sec"><div class="wrap">{top}<div class="grid3">{cards}</div></div></section>'


def _showcase(c: dict, img: dict) -> str:
    s = _d(c.get("showcase"))
    items = [x for x in _list(s.get("items"), 3) if isinstance(x, dict)]
    if not items:
        return ""
    pics = img.get("showcase") or []
    cards = ""
    for i, x in enumerate(items):
        pic = _img(pics[i] if i < len(pics) else None, x.get("title"), "", 40 + i * 70)
        tag = f'<span class="tag">{esc(x["tag"])}</span>' if x.get("tag") else ""
        cards += (f'<article class="show reveal" style="--d:{i * 90}ms"><div class="show-pic">{pic}{tag}</div>'
                  f'<h3>{esc(x.get("title"))}</h3><p>{esc(x.get("text"))}</p></article>')
    return (f'<section class="sec alt"><div class="wrap"><div class="sec-head reveal"><h2>{esc(s.get("title") or "Featured")}</h2>'
            f'<p>{esc(s.get("sub"))}</p></div><div class="grid3 shows">{cards}</div></div></section>')


def _steps(c: dict) -> str:
    s = _d(c.get("steps"))
    items = [x for x in _list(s.get("items"), 4) if isinstance(x, dict)]
    if not items:
        return ""
    cells = "".join(f'<div class="step reveal" style="--d:{i * 80}ms"><span>{i + 1:02d}</span><h3>{esc(x.get("title"))}</h3>'
                    f'<p>{esc(x.get("text"))}</p></div>' for i, x in enumerate(items))
    return (f'<section class="sec"><div class="wrap"><div class="sec-head reveal"><h2>{esc(s.get("title") or "How it works")}</h2></div>'
            f'<div class="steps">{cells}</div></div></section>')


def _pricing(c: dict) -> str:
    p = _d(c.get("pricing"))
    plans = [x for x in _list(p.get("plans"), 3) if isinstance(x, dict)]
    if not plans:
        return ""
    tick = icon("check")
    cards = ""
    for i, x in enumerate(plans):
        hot = bool(x.get("hot"))
        feats = "".join(f"<li>{tick}{esc(li)}</li>" for li in _list(x.get("features"), 6))
        cards += (f'<div class="card plan reveal{" hot" if hot else ""}" style="--d:{i * 80}ms">'
                  f'{"<span class=badge>Most popular</span>" if hot else ""}<h3>{esc(x.get("name"))}</h3>'
                  f'<div class="price"><b>{esc(x.get("price"))}</b><span>{esc(x.get("period"))}</span></div><ul>{feats}</ul>'
                  f'<a class="btn{"" if hot else " ghost"}" href="#/contact">{esc(c.get("cta") or "Get started")}</a></div>')
    return (f'<section class="sec alt"><div class="wrap"><div class="sec-head reveal"><h2>{esc(p.get("title") or "Pricing")}</h2>'
            f'<p>{esc(p.get("sub"))}</p></div><div class="grid3 plans">{cards}</div></div></section>')


def _testimonials(c: dict) -> str:
    items = [x for x in _list(c.get("testimonials"), 3) if isinstance(x, dict)]
    if not items:
        return ""
    cards = "".join(f'<figure class="card quote reveal" style="--d:{i * 80}ms"><div class="stars">★★★★★</div>'
                    f'<blockquote>“{esc(x.get("quote"))}”</blockquote><figcaption><b>{esc(x.get("name"))}</b>'
                    f'<span>{esc(x.get("role"))}</span></figcaption></figure>' for i, x in enumerate(items))
    return (f'<section class="sec"><div class="wrap"><div class="sec-head reveal"><h2>Kind words</h2></div>'
            f'<div class="grid3">{cards}</div></div></section>')


def _cta(c: dict) -> str:
    ct = _d(c.get("contact"))
    return (f'<section class="sec"><div class="wrap"><div class="cta reveal"><h2>{esc(ct.get("title") or "Ready when you are")}</h2>'
            f'<p>{esc(ct.get("text"))}</p><a class="btn inv" href="#/contact">{esc(c.get("cta") or "Get in touch")}</a></div></div></section>')


def _about(c: dict, img: dict) -> str:
    a = _d(c.get("about"))
    paras = "".join(f"<p>{esc(p)}</p>" for p in re.split(r"\n+", str(a.get("text") or "")) if p.strip())
    pts = "".join(f"<li>{icon('check')}{esc(p)}</li>" for p in _list(a.get("points"), 5))
    return (f'<section class="sec"><div class="wrap grid2 about"><div class="about-pic reveal">{_img(img.get("about"), a.get("title") or "About", "", 90)}</div>'
            f'<div class="reveal"><h2>{esc(a.get("title") or "Our story")}</h2>{paras}<ul class="ticks">{pts}</ul></div></div></section>')


def _team(c: dict) -> str:
    team = [x for x in _list(c.get("team"), 4) if isinstance(x, dict)]
    if not team:
        return ""
    cards = "".join(
        f'<div class="card person reveal" style="--d:{i * 80}ms"><span class="avatar" style="--h:{(i * 67) % 360}">'
        f'{esc("".join(w[0] for w in str(x.get("name") or "?").split()[:2]).upper())}</span>'
        f'<h3>{esc(x.get("name"))}</h3><b>{esc(x.get("role"))}</b><p>{esc(x.get("bio"))}</p></div>' for i, x in enumerate(team))
    return (f'<section class="sec alt"><div class="wrap"><div class="sec-head reveal"><h2>The people</h2></div>'
            f'<div class="grid3 team">{cards}</div></div></section>')


def _contact(c: dict) -> str:
    ct = _d(c.get("contact"))
    rows = []
    for key, ic in (("email", "chat"), ("phone", "bolt"), ("address", "home")):
        if ct.get(key):
            v = esc(ct[key])
            link = f'<a href="mailto:{v}">{v}</a>' if key == "email" else v
            rows.append(f'<li>{icon(ic)}<span>{link}</span></li>')
    hours = "".join(f"<li>{esc(h)}</li>" for h in _list(ct.get("hours"), 7))
    return (f'<section class="sec"><div class="wrap grid2 contact"><div class="reveal"><h2>{esc(ct.get("title") or "Say hello")}</h2>'
            f'<p class="lead">{esc(ct.get("text"))}</p><ul class="info">{"".join(rows)}</ul>'
            f'{f"<h3>Hours</h3><ul class=hours>{hours}</ul>" if hours else ""}</div>'
            f'<form class="card form reveal" onsubmit="event.preventDefault();this.classList.add(\'sent\')">'
            f'<label>Name<input required placeholder="Your name"></label><label>Email<input type="email" required placeholder="you@email.com"></label>'
            f'<label>Message<textarea rows="4" placeholder="How can we help?"></textarea></label>'
            f'<button class="btn" type="submit">{esc(c.get("cta") or "Send")}</button>'
            f'<p class="sent-msg">{icon("check")} Thanks! We\'ll be in touch shortly.</p></form></div></section>')


def _faq(c: dict) -> str:
    items = [x for x in _list(c.get("faq"), 6) if isinstance(x, dict)]
    if not items:
        return ""
    rows = "".join(f'<details class="reveal"><summary>{esc(x.get("q"))}<i></i></summary><p>{esc(x.get("a"))}</p></details>' for x in items)
    return (f'<section class="sec alt"><div class="wrap narrow"><div class="sec-head reveal"><h2>Questions, answered</h2></div>'
            f'<div class="faq">{rows}</div></div></section>')


def _page_head(title: str, sub: str = "") -> str:
    return f'<section class="page-head"><div class="wrap reveal"><h1 class="display sm">{esc(title)}</h1><p class="lead">{esc(sub)}</p></div></section>'


# ---- styles
def _css(st: dict) -> str:
    bg, fg, acc, alt = st["bg"], st["fg"], st["acc"], st["alt"]
    dark = _lum(bg) < 0.4
    on_acc = _on(acc)
    upper = "text-transform:uppercase;" if st.get("upper") else ""
    scale = st.get("scale", 1)
    r, br = st["radius"], st["btn"]
    head_alt = "var(--body)" if st.get("script") else "var(--head)"  # script fonts only for display text
    return f"""
:root{{--bg:{bg};--fg:{fg};--acc:{acc};--alt:{alt};--on-acc:{on_acc};--r:{r}px;--br:{br}px;
--head:'{st["head"]}',{'Georgia,serif' if st["head"] in ('Libre Baskerville','Fraunces','Cormorant Garamond','Playfair Display','Great Vibes') else 'system-ui,sans-serif'};
--body:'{st["body"]}',system-ui,-apple-system,'Segoe UI',sans-serif;
--muted:color-mix(in srgb,var(--fg) 62%,var(--bg));--line:color-mix(in srgb,var(--fg) 12%,var(--bg));
--card:color-mix(in srgb,var(--fg) {6 if dark else 3}%,var(--bg));--alt-bg:color-mix(in srgb,var(--fg) {5 if dark else 4}%,var(--bg));
--ease:cubic-bezier(.2,.7,.2,1)}}
*{{box-sizing:border-box;margin:0}}html{{scroll-behavior:smooth}}
body{{background:var(--bg);color:var(--fg);font:400 17px/1.65 var(--body);-webkit-font-smoothing:antialiased;overflow-x:hidden}}
img{{display:block;max-width:100%}}a{{color:inherit}}
.wrap{{width:min(1180px,100% - 48px);margin:0 auto}}.narrow{{width:min(780px,100% - 48px)}}
h1,h2,h3{{font-family:{head_alt};font-weight:{st["weight"]};letter-spacing:{st["track"]};line-height:1.08;{upper}}}
.display{{font-family:var(--head);font-size:calc(clamp(2.6rem,6vw,5.2rem) * {scale});line-height:1.02}}
.display.sm{{font-size:calc(clamp(2.2rem,4.6vw,3.8rem) * {scale})}}
h2{{font-size:clamp(1.9rem,3.4vw,2.9rem)}}h3{{font-size:1.2rem;line-height:1.25}}
.lead{{font-size:clamp(1.05rem,1.5vw,1.25rem);color:var(--muted);max-width:40em;margin-top:18px}}
.eyebrow{{display:inline-flex;gap:8px;align-items:center;font-size:.8rem;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--acc);margin-bottom:18px}}
.eyebrow::before{{content:"";width:26px;height:2px;background:currentColor}}
.btns{{display:flex;flex-wrap:wrap;gap:12px;margin-top:30px}}
.btn{{display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:14px 26px;border-radius:var(--br);background:var(--acc);color:var(--on-acc);
font-weight:700;text-decoration:none;border:2px solid var(--acc);transition:transform .25s var(--ease),box-shadow .25s,background .25s;cursor:pointer;font:inherit;font-weight:700;{upper}}}
.btn:hover{{transform:translateY(-2px);box-shadow:0 12px 30px -10px var(--acc)}}
.btn.ghost{{background:transparent;color:var(--fg);border-color:var(--line)}}.btn.ghost:hover{{border-color:var(--fg);box-shadow:none}}
.btn.inv{{background:var(--on-acc);color:var(--acc);border-color:var(--on-acc)}}
/* header */
.top{{position:sticky;top:0;z-index:50;backdrop-filter:saturate(1.6) blur(14px);background:color-mix(in srgb,var(--bg) 78%,transparent);border-bottom:1px solid transparent;transition:border-color .3s}}
.top.scrolled{{border-color:var(--line)}}
.top .wrap{{display:flex;align-items:center;gap:28px;height:74px}}
.logo{{font-family:var(--head);font-weight:{max(700, st["weight"])};font-size:{1.7 if st.get("script") else 1.35}rem;text-decoration:none;letter-spacing:{st["track"]};{upper}display:flex;align-items:center;gap:10px}}
.logo i{{width:12px;height:12px;border-radius:{min(r, 6) if r else 0}px;background:var(--acc);display:inline-block;transform:rotate(45deg)}}
.nav{{display:flex;gap:6px;margin-left:auto}}
.nav a{{text-decoration:none;padding:8px 14px;border-radius:999px;color:var(--muted);font-weight:600;font-size:.95rem;transition:color .2s,background .2s}}
.nav a:hover,.nav a.on{{color:var(--fg);background:var(--card)}}
.top .btn{{padding:10px 20px}}
.burger{{display:none;margin-left:auto;background:none;border:0;color:var(--fg);width:44px;height:44px;cursor:pointer}}
.burger span{{display:block;width:22px;height:2px;background:currentColor;margin:5px auto;transition:transform .3s}}
/* pages */
main>[data-page]{{display:none}}main>[data-page].on{{display:block;animation:pageIn .55s var(--ease) both}}
@keyframes pageIn{{from{{opacity:0;transform:translateY(14px)}}to{{opacity:1;transform:none}}}}
.reveal{{opacity:0;transform:translateY(26px);transition:opacity .8s var(--ease),transform .8s var(--ease);transition-delay:var(--d,0ms)}}
.reveal.in{{opacity:1;transform:none}}
.still .reveal{{opacity:1;transform:none;transition:none}}.still .hero-bg,.still .float-card{{animation:none}}
@media (prefers-reduced-motion:reduce){{.reveal{{opacity:1;transform:none;transition:none}}main>[data-page].on{{animation:none}}.mq-track{{animation:none!important}}}}
/* hero */
.hero{{position:relative;padding:clamp(48px,8vw,110px) 0}}
.grid2{{display:grid;grid-template-columns:1.05fr .95fr;gap:clamp(32px,5vw,72px);align-items:center}}
.split-pic,.hero-frame,.about-pic,.ed-pic{{position:relative;border-radius:var(--r);overflow:hidden;box-shadow:0 30px 80px -40px rgba(0,0,0,.45)}}
.split-pic img,.split-pic .ph{{width:100%;aspect-ratio:4/4.4;object-fit:cover}}
.split-pic img,.hero-frame img,.show-pic img,.about-pic img,.ed-pic img,.arch img{{transition:transform 1.2s var(--ease)}}
.split-pic:hover img,.hero-frame:hover img,.show:hover .show-pic img,.about-pic:hover img{{transform:scale(1.04)}}
.float-card{{position:absolute;left:18px;bottom:18px;background:var(--bg);color:var(--fg);border-radius:calc(var(--r) * .7 + 4px);padding:14px 18px;display:grid;box-shadow:0 18px 40px -18px rgba(0,0,0,.5);animation:floaty 5s ease-in-out infinite}}
.float-card b{{font-family:var(--head);font-size:1.6rem;line-height:1.1;color:var(--acc)}}.float-card span{{font-size:.85rem;color:var(--muted)}}
@keyframes floaty{{50%{{transform:translateY(-8px)}}}}
.hero-overlay{{min-height:min(92vh,860px);display:flex;align-items:flex-end;color:#fff;padding-bottom:clamp(56px,8vw,96px);overflow:hidden}}
.hero-bg{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;animation:kb 18s ease-in-out infinite alternate}}
@keyframes kb{{to{{transform:scale(1.1) translate(-1.5%,-1%)}}}}
.hero-shade{{position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.15),rgba(0,0,0,.25) 40%,rgba(0,0,0,.78))}}
.hero-in{{position:relative}}.hero-overlay .lead{{color:rgba(255,255,255,.84)}}.hero-overlay .btn.ghost{{color:#fff;border-color:rgba(255,255,255,.45)}}
.hero-overlay .eyebrow{{color:var(--acc)}}
.hero-center{{text-align:center}}.hero-center .lead{{margin-left:auto;margin-right:auto}}.hero-center .btns{{justify-content:center}}
.hero-center .eyebrow::before{{display:none}}
.hero-frame{{margin-top:56px;border:1px solid var(--line)}}.hero-frame img,.hero-frame .ph{{width:100%;aspect-ratio:16/7.5;object-fit:cover}}
.ed-grid{{display:grid;grid-template-columns:1.4fr .6fr;gap:clamp(28px,5vw,80px);align-items:end;border-bottom:1px solid var(--fg);padding-bottom:clamp(32px,5vw,64px)}}
.ed-pic img,.ed-pic .ph{{width:100%;aspect-ratio:3/4;object-fit:cover}}
.arch{{border-radius:999px 999px var(--r) var(--r);overflow:hidden;box-shadow:0 30px 80px -40px rgba(0,0,0,.35)}}
.arch img,.arch .ph{{width:100%;aspect-ratio:3/4;object-fit:cover}}
.ph{{background:radial-gradient(120% 90% at 20% 10%,hsl(var(--h) 70% 72%),transparent 60%),linear-gradient(135deg,hsl(calc(var(--h) + 40) 55% 45%),hsl(calc(var(--h) + 90) 50% 25%))}}
/* bands */
.band{{border-block:1px solid var(--line);background:var(--alt-bg)}}
.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:24px;padding:40px 0}}
.stat b{{display:block;font-family:var(--head);font-size:clamp(2rem,4vw,3rem);line-height:1;color:var(--acc);{upper}}}.stat span{{color:var(--muted);font-size:.95rem}}
.marquee{{overflow:hidden;border-block:1px solid var(--line);background:var(--acc);color:var(--on-acc);padding:18px 0}}
.mq-track{{display:flex;gap:34px;width:max-content;animation:mq 38s linear infinite;font-family:var(--head);font-size:1.25rem;white-space:nowrap;{upper}}}
.mq-track b{{font-weight:800}}.mq-track i{{font-style:normal;opacity:.6}}
@keyframes mq{{to{{transform:translateX(-50%)}}}}
/* sections */
.sec{{padding:clamp(64px,9vw,120px) 0}}.sec.alt{{background:var(--alt-bg)}}
.sec-head{{max-width:720px;margin-bottom:48px}}.sec-head p{{color:var(--muted);margin-top:14px;font-size:1.1rem}}
.grid3{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:22px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:30px;transition:transform .35s var(--ease),box-shadow .35s,border-color .35s}}
.card:hover{{transform:translateY(-4px);box-shadow:0 26px 60px -34px rgba(0,0,0,.4);border-color:color-mix(in srgb,var(--acc) 40%,var(--line))}}
.feat .ico{{width:48px;height:48px;border-radius:calc(var(--r) * .5 + 4px);display:grid;place-items:center;background:color-mix(in srgb,var(--acc) 15%,var(--bg));color:var(--acc);margin-bottom:22px}}
.feat .ico svg{{width:24px;height:24px}}.feat p,.show p,.step p,.person p{{color:var(--muted);margin-top:10px}}
.show-pic{{position:relative;border-radius:var(--r);overflow:hidden;margin-bottom:20px}}
.show-pic img,.show-pic .ph{{width:100%;aspect-ratio:4/3;object-fit:cover}}
.tag{{position:absolute;top:14px;left:14px;background:var(--bg);color:var(--fg);font-size:.78rem;font-weight:700;padding:6px 12px;border-radius:999px}}
.steps{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:28px;counter-reset:s}}
.step{{border-top:2px solid var(--fg);padding-top:22px}}.step span{{font-family:var(--head);font-size:1rem;color:var(--acc);font-weight:700;display:block;margin-bottom:10px}}
.plan{{display:flex;flex-direction:column;gap:18px;position:relative}}
.plan.hot{{background:var(--fg);color:var(--bg);border-color:var(--fg)}}.plan.hot .price span,.plan.hot li{{color:color-mix(in srgb,var(--bg) 75%,var(--fg))}}
.plan.hot .btn.ghost{{color:var(--bg)}}
.badge{{position:absolute;top:-13px;right:24px;background:var(--acc);color:var(--on-acc);font-size:.75rem;font-weight:800;padding:5px 12px;border-radius:999px}}
.price b{{font-family:var(--head);font-size:2.6rem;line-height:1}}.price span{{color:var(--muted);margin-left:6px}}
.plan ul,.ticks,.info,.hours{{list-style:none;padding:0;display:grid;gap:10px}}
.plan li,.ticks li,.info li{{display:flex;gap:10px;align-items:flex-start}}
.plan li svg,.ticks li svg,.info li svg{{width:20px;height:20px;flex:none;color:var(--acc);margin-top:3px}}.plan .btn{{margin-top:auto}}
.quote blockquote{{font-size:1.12rem;line-height:1.6;margin:14px 0 22px}}.stars{{color:var(--acc);letter-spacing:3px}}
.quote figcaption{{display:grid}}.quote figcaption span{{color:var(--muted);font-size:.9rem}}
.cta{{border-radius:calc(var(--r) * 1.3);padding:clamp(40px,7vw,84px);background:var(--acc);color:var(--on-acc);text-align:center;position:relative;overflow:hidden}}
.cta::after{{content:"";position:absolute;width:420px;height:420px;border-radius:50%;background:color-mix(in srgb,var(--on-acc) 12%,transparent);right:-120px;top:-180px}}
.cta p{{max-width:36em;margin:16px auto 30px;opacity:.85}}
.about-pic img,.about-pic .ph{{width:100%;aspect-ratio:4/5;object-fit:cover}}.about h2{{margin-bottom:20px}}.about p{{color:var(--muted);margin-bottom:14px}}
.ticks{{margin-top:22px}}
.person .avatar{{width:64px;height:64px;border-radius:50%;display:grid;place-items:center;font-family:var(--head);font-size:1.3rem;font-weight:700;color:#fff;
background:linear-gradient(135deg,var(--acc),hsl(var(--h) 45% 40%));margin-bottom:18px}}.person b{{display:block;color:var(--acc);font-size:.9rem;margin-top:4px}}
.page-head{{padding:clamp(56px,8vw,110px) 0 clamp(24px,4vw,48px);border-bottom:1px solid var(--line)}}
.contact h3{{margin:28px 0 10px}}.info{{margin-top:26px}}.info a{{text-decoration:none;border-bottom:1px solid var(--line)}}.hours li{{color:var(--muted)}}
.form{{display:grid;gap:16px}}.form label{{display:grid;gap:6px;font-weight:600;font-size:.92rem}}
.form input,.form textarea{{font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);border-radius:calc(var(--r) * .5 + 4px);padding:13px 14px;transition:border-color .2s,box-shadow .2s}}
.form input:focus,.form textarea:focus{{outline:0;border-color:var(--acc);box-shadow:0 0 0 4px color-mix(in srgb,var(--acc) 18%,transparent)}}
.sent-msg{{display:none;align-items:center;gap:8px;color:var(--acc);font-weight:700}}.sent-msg svg{{width:20px}}.form.sent .sent-msg{{display:flex}}
.faq{{display:grid;gap:12px}}details{{background:var(--card);border:1px solid var(--line);border-radius:calc(var(--r) * .6 + 4px);padding:20px 24px}}
summary{{cursor:pointer;font-weight:700;list-style:none;display:flex;justify-content:space-between;gap:16px}}summary::-webkit-details-marker{{display:none}}
summary i{{width:12px;height:12px;border-right:2px solid var(--acc);border-bottom:2px solid var(--acc);transform:rotate(45deg);transition:transform .3s;flex:none;margin-top:6px}}
details[open] summary i{{transform:rotate(-135deg)}}details p{{color:var(--muted);margin-top:12px}}
footer{{border-top:1px solid var(--line);padding:56px 0 40px;margin-top:20px}}
.foot{{display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:32px}}.foot p,.foot a{{color:var(--muted);text-decoration:none;display:block;margin-top:8px}}.foot a:hover{{color:var(--fg)}}
.legal{{margin-top:40px;color:var(--muted);font-size:.85rem}}
@media (max-width:860px){{.grid2,.ed-grid,.foot{{grid-template-columns:1fr}}.nav,.top .btn{{display:none}}.burger{{display:block}}
.top.open .nav{{display:flex;position:absolute;top:74px;left:0;right:0;flex-direction:column;background:var(--bg);padding:16px 24px 24px;border-bottom:1px solid var(--line)}}
.top.open .burger span:first-child{{transform:translateY(3.5px) rotate(45deg)}}.top.open .burger span:last-child{{transform:translateY(-3.5px) rotate(-45deg)}}
.hero-overlay{{min-height:80vh}}}}
"""


_JS = """
(function(){
  if(/[?&]still/.test(location.search))document.documentElement.classList.add('still');
  var pages=[].slice.call(document.querySelectorAll('main>[data-page]'));
  var links=[].slice.call(document.querySelectorAll('[data-link]'));
  var top=document.querySelector('.top');
  var io='IntersectionObserver' in window?new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){e.target.classList.add('in');io.unobserve(e.target);}});},{threshold:.12,rootMargin:'0px 0px -6% 0px'}):null;
  function watch(root){[].slice.call(root.querySelectorAll('.reveal:not(.in)')).forEach(function(el){io?io.observe(el):el.classList.add('in');});}
  function show(){
    var id=(location.hash.replace(/^#\\/?/,'')||'home').split('/')[0];
    if(!pages.some(function(p){return p.dataset.page===id;}))id='home';
    pages.forEach(function(p){p.classList.toggle('on',p.dataset.page===id);});
    links.forEach(function(a){a.classList.toggle('on',a.dataset.link===id);});
    top.classList.remove('open');
    window.scrollTo(0,0);
    watch(document.querySelector('main>[data-page="'+id+'"]'));
  }
  window.addEventListener('hashchange',show);
  window.addEventListener('scroll',function(){top.classList.toggle('scrolled',window.scrollY>8);},{passive:true});
  document.querySelector('.burger').addEventListener('click',function(){top.classList.toggle('open');});
  show();
})();
"""


def render(content: dict, style_id: str, images: dict | None = None) -> str:
    c = content if isinstance(content, dict) else {}
    st = STYLES.get(style_id) or STYLES["northwind"]
    img = images or {}
    brand = str(c.get("brand") or "Studio")
    offer = str(_d(c.get("nav")).get("offer") or "Services")[:24]
    fonts = "&".join("family=" + f.replace(" ", "+") + ":wght@300;400;500;600;700;800"
                     for f in dict.fromkeys([st["head"], st["body"]]) if f != "Great Vibes")
    if st["head"] == "Great Vibes":
        fonts += "&family=Great+Vibes"
    nav = "".join(f'<a href="#/{k}" data-link="{k}">{esc(v)}</a>' for k, v in
                  (("home", "Home"), ("offer", offer), ("about", "About"), ("contact", "Contact")))
    ct = _d(c.get("contact"))
    feats = _d(c.get("features"))
    home = (_hero(c, st, img) + _stats(c, st) + _features(c, 3) + _showcase(c, img) + _testimonials(c) + _cta(c))
    offer_page = (_page_head(feats.get("title") or offer, feats.get("sub") or c.get("tagline") or "")
                  + _features(c, 6, head=False) + _steps(c) + _pricing(c) + _cta(c))
    about_page = (_page_head(_d(c.get("about")).get("title") or f"About {brand}", c.get("tagline") or "")
                  + _about(c, img) + _stats(c, dict(st, marquee=False)) + _team(c))
    contact_page = _page_head(ct.get("title") or "Contact", ct.get("text") or "") + _contact(c) + _faq(c)
    reach = "".join(f"<p>{esc(ct[k])}</p>" for k in ("email", "phone", "address") if ct.get(k))
    foot = (f'<footer><div class="wrap"><div class="foot"><div><a class="logo" href="#/home"><i></i>{esc(brand)}</a>'
            f'<p>{esc(c.get("tagline"))}</p></div><div><b>Explore</b>{nav}</div>'
            f'<div><b>Contact</b>{reach}</div></div>'
            f'<p class="legal">© {esc(brand)}. All rights reserved.</p></div></footer>')
    desc = esc(c.get("tagline") or _d(c.get("hero")).get("sub") or brand)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(brand)}</title><meta name="description" content="{desc}">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?{fonts}&display=swap" rel="stylesheet">
<style>{_css(st)}</style></head>
<body><header class="top"><div class="wrap"><a class="logo" href="#/home"><i></i>{esc(brand)}</a><nav class="nav">{nav}</nav>
<a class="btn" href="#/contact">{esc(c.get("cta") or "Get in touch")}</a>
<button class="burger" type="button" aria-label="Menu"><span></span><span></span></button></div></header>
<main><div data-page="home">{home}</div><div data-page="offer">{offer_page}</div><div data-page="about">{about_page}</div>
<div data-page="contact">{contact_page}</div></main>{foot}
<script>{_JS}</script></body></html>"""
