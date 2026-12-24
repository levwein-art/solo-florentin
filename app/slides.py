"""Слайды карусели 1080×1350 (4:5, формат Instagram): тематическая картинка + наш текст.

Три вида слайдов: hook (обложка: картинка во весь слайд, крупный цепляющий заголовок), point (картинка сверху,
номер, заголовок и 2–4 пункта, кегль подбирается так, чтобы текст заполнял слайд) и cta (что мы делаем, цена,
адрес сайта). Картинка — от Gemini, если подключён, иначе тематический мотив: цвета флага страны и значок темы.
Текст рисуем сами (шрифт Inter): без опечаток в DE/RU и в одном стиле. JPEG — формат, который берёт Instagram."""
import io
import math
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

W, H = 1080, 1350
PAD = 80
FONTS = Path(__file__).resolve().parent / "assets" / "fonts"
NAVY = (10, 45, 37)  # тёмный фон слайда
BRAND = (15, 61, 51)
ACCENT = (240, 89, 63)
SOFT = (226, 238, 232)
MUTED = (185, 209, 200)
WHITE = (255, 255, 255)
BAND_H = 500  # высота картинки на слайдах с пунктами

SWIPE = {"ru": "Листайте", "de": "Weiter", "en": "Swipe"}
ICONS = ("passport", "plane", "border", "calendar", "document", "money", "clock", "check", "warning", "globe")

# Цвета флагов для тематического фона без ИИ (два главных цвета)
THEME = {
    "russia": ((0, 57, 166), (213, 43, 30)), "india": ((255, 153, 51), (19, 136, 8)),
    "usa": ((60, 59, 110), (178, 34, 52)), "uk": ((1, 33, 105), (200, 16, 46)),
    "china": ((222, 41, 16), (255, 200, 0)), "saudi-arabia": ((0, 108, 53), (0, 64, 36)),
    "vietnam": ((218, 37, 29), (255, 205, 0)), "thailand": ((45, 42, 74), (165, 25, 49)),
    "egypt": ((206, 17, 38), (40, 40, 40)), "kenya": ((187, 0, 0), (0, 102, 0)),
    "cambodia": ((3, 46, 161), (224, 0, 37)), "australia": ((1, 33, 105), (228, 0, 43)),
    "new-zealand": ((1, 33, 105), (204, 20, 43)), "uzbekistan": ((0, 153, 181), (30, 181, 58)),
    "belarus": ((200, 49, 62), (0, 121, 52)), "kazakhstan": ((0, 175, 202), (254, 197, 4)),
}
DEFAULT_THEME = (BRAND, (63, 122, 105))


@lru_cache(maxsize=32)
def _font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / ("Inter-Bold.otf" if bold else "Inter-Regular.otf")), size)


@lru_cache(maxsize=1)
def _mark() -> Image.Image:
    """Знак из логотипа (tools/brand/make_logo.py), белый, для тёмного фона."""
    return Image.open(FONTS.parent / "mark.png").convert("RGBA").resize((52, 52), Image.LANCZOS)


def host() -> str:
    return urlparse(config.PUBLIC_BASE_URL).netloc or "soloflorentin.de"


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    lines = []
    for para in (text or "").split("\n"):
        line = ""
        for word in para.split():
            test = f"{line} {word}".strip()
            if draw.textlength(test, font=font) <= width or not line:
                line = test
            else:
                lines.append(line)
                line = word
        if line:
            lines.append(line)
    return lines


# ---------- фон: картинка ИИ или тематический мотив ----------

def _cover(data: bytes, w: int, h: int) -> Image.Image | None:
    try:
        src = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:  # noqa: BLE001 — битая картинка: будет мотив
        return None
    scale = max(w / src.width, h / src.height)
    src = src.resize((max(w, round(src.width * scale)), max(h, round(src.height * scale))), Image.LANCZOS)
    left, top = (src.width - w) // 2, (src.height - h) // 3
    return src.crop((left, top, left + w, top + h))


def _gradient(w: int, h: int, c1, c2) -> Image.Image:
    mask = Image.linear_gradient("L").rotate(-35, expand=True).resize((w, h))
    return Image.composite(Image.new("RGB", (w, h), c2), Image.new("RGB", (w, h), c1), mask)


def _motif(w: int, h: int, country: str, icon: str, seed: int = 0) -> Image.Image:
    """Фон без ИИ: тёмно-зелёный с мягкими пятнами в цветах флага, штриховка и крупный полупрозрачный значок темы."""
    c1, c2 = THEME.get(country, DEFAULT_THEME)
    img = _gradient(w, h, BRAND, NAVY)
    for color, (fx, fy, fr, alpha) in ((c1, (0.12 + 0.1 * (seed % 2), 0.1, 0.75, 150)), (c2, (0.95, 0.75, 0.6, 120))):
        glow = Image.new("L", (w, h), 0)
        r = int(max(w, h) * fr * 0.6)
        cx, cy = int(w * fx), int(h * fy)
        ImageDraw.Draw(glow).ellipse((cx - r, cy - r, cx + r, cy + r), fill=alpha)
        glow = glow.filter(ImageFilter.GaussianBlur(r // 2))
        img = Image.composite(Image.new("RGB", (w, h), color), img, glow)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for x in range(-h, w, 46):  # тонкая диагональная штриховка
        d.line((x, h, x + h, 0), fill=(255, 255, 255, 9), width=2)
    size = int(min(h * 0.62, w * 0.42))
    cy = int(min(h * 0.5, w * 0.3)) + 40  # на высоких слайдах значок сверху, чтобы не мешать тексту
    if icon != "none":
        draw_icon(d, icon or "globe", (w - size // 2 - int(w * 0.1), cy), size, (255, 255, 255, 64), max(8, size // 22))
    img.paste(layer, (0, 0), layer)
    return img


def _fade(img: Image.Image, start: float, end: float, strength: int = 255, color=NAVY) -> Image.Image:
    """Плавно уводим картинку в тёмно-зелёный от доли высоты start до end."""
    w, h = img.size
    col = Image.new("L", (1, h), 0)
    for y in range(h):
        t = (y / h - start) / max(.01, end - start)
        col.putpixel((0, y), int(max(0, min(1, t)) ** 1.4 * strength))
    return Image.composite(Image.new("RGB", (w, h), color), img, col.resize((w, h)))


# ---------- значки ----------

def draw_icon(d: ImageDraw.ImageDraw, name: str, center: tuple[int, int], size: int, color, width: int) -> None:
    cx, cy = center
    s = size / 2

    def box(fx0, fy0, fx1, fy1):
        return (cx + fx0 * s, cy + fy0 * s, cx + fx1 * s, cy + fy1 * s)

    if name == "passport":
        d.rounded_rectangle(box(-.62, -.85, .62, .85), radius=s * .1, outline=color, width=width)
        d.ellipse(box(-.33, -.5, .33, .16), outline=color, width=width)
        d.line((cx - s * .33, cy - s * .17, cx + s * .33, cy - s * .17), fill=color, width=width // 2)
        d.ellipse(box(-.14, -.5, .14, .16), outline=color, width=width // 2)
        d.line((cx - s * .35, cy + s * .48, cx + s * .35, cy + s * .48), fill=color, width=width)
    elif name == "plane":
        pts = [(0, -.95), (.12, -.75), (.12, -.2), (.9, .25), (.9, .42), (.12, .15), (.12, .6), (.35, .8), (.35, .92),
               (0, .82), (-.35, .92), (-.35, .8), (-.12, .6), (-.12, .15), (-.9, .42), (-.9, .25), (-.12, -.2),
               (-.12, -.75)]
        poly = [(cx + x * s, cy + y * s) for x, y in pts]
        d.line(poly + [poly[0]], fill=color, width=width, joint="curve")
    elif name == "border":
        d.rectangle(box(-.85, -.2, -.7, .9), outline=color, width=width)
        d.rectangle(box(.7, -.2, .85, .9), outline=color, width=width)
        d.rounded_rectangle(box(-.7, -.42, .7, -.22), radius=s * .05, outline=color, width=width)
        for i in range(4):
            x0 = -.6 + i * .34
            d.line((cx + x0 * s, cy - .22 * s, cx + (x0 + .15) * s, cy - .42 * s), fill=color, width=width)
        d.line((cx - s, cy + .9 * s, cx + s, cy + .9 * s), fill=color, width=width)
    elif name == "calendar":
        d.rounded_rectangle(box(-.85, -.7, .85, .85), radius=s * .1, outline=color, width=width)
        d.line((cx - .85 * s, cy - .32 * s, cx + .85 * s, cy - .32 * s), fill=color, width=width)
        for fx in (-.45, .45):
            d.line((cx + fx * s, cy - .9 * s, cx + fx * s, cy - .55 * s), fill=color, width=width)
        for row in range(3):
            for col in range(4):
                x, y = cx + (-.55 + col * .37) * s, cy + (-.05 + row * .3) * s
                r = width * .7
                d.ellipse((x - r, y - r, x + r, y + r), fill=color)
    elif name == "document":
        d.line([(cx - .6 * s, cy - .85 * s), (cx + .25 * s, cy - .85 * s), (cx + .6 * s, cy - .5 * s),
                (cx + .6 * s, cy + .85 * s), (cx - .6 * s, cy + .85 * s), (cx - .6 * s, cy - .85 * s)], fill=color, width=width)
        d.line([(cx + .25 * s, cy - .85 * s), (cx + .25 * s, cy - .5 * s), (cx + .6 * s, cy - .5 * s)], fill=color, width=width)
        for i in range(4):
            y = cy + (-.2 + i * .25) * s
            d.line((cx - .38 * s, y, cx + (.38 if i < 3 else .1) * s, y), fill=color, width=width)
    elif name == "money":
        d.ellipse(box(-.85, -.85, .85, .85), outline=color, width=width)
        d.arc(box(-.45, -.5, .55, .5), 50, 310, fill=color, width=width)
        for fy in (-.1, .12):
            d.line((cx - .55 * s, cy + fy * s, cx + .1 * s, cy + fy * s), fill=color, width=width)
    elif name == "clock":
        d.ellipse(box(-.85, -.85, .85, .85), outline=color, width=width)
        d.line((cx, cy, cx, cy - .55 * s), fill=color, width=width)
        d.line((cx, cy, cx + .4 * s, cy + .2 * s), fill=color, width=width)
    elif name == "check":
        d.ellipse(box(-.85, -.85, .85, .85), outline=color, width=width)
        d.line([(cx - .4 * s, cy), (cx - .1 * s, cy + .3 * s), (cx + .45 * s, cy - .32 * s)], fill=color, width=width, joint="curve")
    elif name == "warning":
        d.line([(cx, cy - .85 * s), (cx + .9 * s, cy + .75 * s), (cx - .9 * s, cy + .75 * s), (cx, cy - .85 * s)],
               fill=color, width=width, joint="curve")
        d.line((cx, cy - .3 * s, cx, cy + .25 * s), fill=color, width=width)
        r = width * .8
        d.ellipse((cx - r, cy + .5 * s - r, cx + r, cy + .5 * s + r), fill=color)
    else:  # globe
        d.ellipse(box(-.85, -.85, .85, .85), outline=color, width=width)
        d.ellipse(box(-.4, -.85, .4, .85), outline=color, width=width)
        d.line((cx - .85 * s, cy, cx + .85 * s, cy), fill=color, width=width)
        for fy in (-.45, .45):
            half = math.sqrt(max(0, .85 ** 2 - fy ** 2))
            d.line((cx - half * s, cy + fy * s, cx + half * s, cy + fy * s), fill=color, width=width)


def _check_mark(d, x: int, y: int, size: int) -> None:
    d.ellipse((x, y, x + size, y + size), fill=ACCENT)
    w = max(3, size // 9)
    d.line([(x + size * .27, y + size * .52), (x + size * .44, y + size * .69), (x + size * .74, y + size * .34)],
           fill=NAVY, width=w, joint="curve")


# ---------- общие элементы ----------

def _chrome(d, i: int, total: int, lang: str, last: bool) -> None:
    """Верх: марка и номер слайда; низ: адрес сайта и «листайте»."""
    d._image.paste(_mark(), (PAD, 48), _mark())
    d.text((PAD + 66, 62), config.OFFICE["name"].upper(), font=_font(True, 26), fill=WHITE)
    if total > 1:
        num = f"{i + 1}/{total}"
        f = _font(True, 26)
        tw = d.textlength(num, font=f)
        d.rounded_rectangle((W - PAD - tw - 32, 52, W - PAD, 98), radius=23, fill=(255, 255, 255))
        d.text((W - PAD - tw - 16, 59), num, font=f, fill=NAVY)
    d.text((PAD, H - 84), host(), font=_font(False, 28), fill=MUTED)
    if not last:
        f = _font(True, 28)
        hint = SWIPE.get(lang, SWIPE["de"])
        tw = d.textlength(hint, font=f)
        x = W - PAD - tw - 58
        d.text((x, H - 84), hint, font=f, fill=WHITE)
        ax, ay = W - PAD - 34, H - 68
        d.line((ax, ay, ax + 34, ay), fill=ACCENT, width=5)
        d.line([(ax + 20, ay - 13), (ax + 34, ay), (ax + 20, ay + 13)], fill=ACCENT, width=5, joint="curve")


def _layout_text(d, title: str, body: str, bullets: list[str], width: int, height: int, sizes):
    """Подобрать самый крупный кегль, при котором всё влезает в height. Вернуть (кегли, строки, высоту)."""
    for t_size, b_size in sizes:
        tf, bf = _font(True, t_size), _font(False, b_size)
        tl = _wrap(d, title, tf, width)
        bl = _wrap(d, body, bf, width) if body else []
        items = [_wrap(d, b, bf, width - int(b_size * 1.6)) for b in bullets]
        h = len(tl) * int(t_size * 1.15)
        if bl:
            h += 30 + len(bl) * int(b_size * 1.4)
        if items:
            h += 34 + sum(len(x) * int(b_size * 1.38) + 22 for x in items)
        if h <= height:
            return (tf, bf), (tl, bl, items), h
    return (tf, bf), (tl, bl, items), h


def _draw_text(d, x: int, y: int, fonts, lines) -> int:
    tf, bf = fonts
    tl, bl, items = lines
    for ln in tl:
        d.text((x, y), ln, font=tf, fill=WHITE)
        y += int(tf.size * 1.15)
    if bl:
        y += 30
        for ln in bl:
            d.text((x, y), ln, font=bf, fill=SOFT)
            y += int(bf.size * 1.4)
    if items:
        y += 34
        mark = int(bf.size * 1.0)
        for item in items:
            _check_mark(d, x, y + int(bf.size * .12), mark)
            yy = y
            for ln in item:
                d.text((x + int(bf.size * 1.6), yy), ln, font=bf, fill=SOFT)
                yy += int(bf.size * 1.38)
            y = yy + 22
    return y


# ---------- виды слайдов ----------

def _hook(s: dict, img: Image.Image, lang: str, total: int, country: str) -> Image.Image:
    img = _fade(img, .30, .78)
    d = ImageDraw.Draw(img)
    _chrome(d, 0, total, lang, total == 1)
    tag = (s.get("tag") or "").upper().strip()
    width = W - 2 * PAD
    fonts, lines, h = _layout_text(d, s.get("title", ""), s.get("text", ""), [], width, 600,
                                   [(118, 44), (106, 42), (96, 40), (86, 38), (76, 36), (66, 34)])
    y = H - 150 - h
    if tag:
        f = _font(True, 28)
        tw = d.textlength(tag, font=f)
        d.rounded_rectangle((PAD, y - 82, PAD + tw + 44, y - 32), radius=25, fill=ACCENT)
        d.text((PAD + 22, y - 74), tag, font=f, fill=NAVY)
    _draw_text(d, PAD, y, fonts, lines)
    return img


def _point(s: dict, n: int, band: Image.Image, lang: str, total: int) -> Image.Image:
    img = Image.new("RGB", (W, H), NAVY)
    img.paste(_fade(band, .45, 1.0), (0, 0))
    d = ImageDraw.Draw(img)
    _chrome(d, n, total, lang, n == total - 1)
    num = f"{n:02d}"
    nf = _font(True, 92)
    nw = d.textlength(num, font=nf)
    d.rounded_rectangle((PAD - 6, BAND_H - 92, PAD + nw + 34, BAND_H + 26), radius=22, fill=ACCENT)
    d.text((PAD + 14, BAND_H - 86), num, font=nf, fill=NAVY)
    top = BAND_H + 70
    bullets = [b for b in (s.get("bullets") or []) if b.strip()][:4]
    fonts, lines, h = _layout_text(d, s.get("title", ""), s.get("text", ""), bullets, W - 2 * PAD, H - 130 - top,
                                   [(84, 52), (78, 50), (74, 48), (70, 46), (66, 44), (62, 42), (58, 40), (54, 38), (50, 36), (46, 32), (42, 30)])
    # если текста мало — опускаем блок к центру свободного места, чтобы не было «дыры» внизу
    y = top + max(0, (H - 130 - top - h) // 2)
    _draw_text(d, PAD, y, fonts, lines)
    return img


def _cta(s: dict, n: int, bg: Image.Image, lang: str, total: int) -> Image.Image:
    img = _fade(bg, .0, .55, 225)
    d = ImageDraw.Draw(img)
    _chrome(d, n, total, lang, True)
    width = W - 2 * PAD
    bullets = [b for b in (s.get("bullets") or []) if b.strip()][:4]
    price = (s.get("price") or "").strip()
    fonts, lines, h = _layout_text(d, s.get("title", ""), s.get("text", ""), bullets, width, 760,
                                   [(100, 50), (92, 48), (84, 46), (76, 42), (68, 40), (60, 36), (54, 34)])
    block = h + (120 if price else 0) + 150
    y = max(170, (H - block) // 2)
    y = _draw_text(d, PAD, y, fonts, lines) + 30
    if price:
        f = _font(True, 40)
        tw = d.textlength(price, font=f)
        d.rounded_rectangle((PAD, y, PAD + tw + 56, y + 76), radius=38, outline=ACCENT, width=4)
        d.text((PAD + 28, y + 14), price, font=f, fill=WHITE)
        y += 110
    f = _font(True, 44)
    label = f"{host()}  →"
    tw = d.textlength(label, font=f)
    d.rounded_rectangle((PAD, y, PAD + tw + 72, y + 96), radius=48, fill=ACCENT)
    d.text((PAD + 36, y + 22), label, font=f, fill=NAVY)
    phone = config.OFFICE.get("phone")
    if phone:
        d.text((PAD, y + 124), f"Tel. {phone}", font=_font(False, 32), fill=MUTED)
    return img


def render(slides: list[dict], lang: str, images: list[bytes | None] | None = None, country: str = "") -> list[bytes]:
    """Нарисовать все слайды. slides: [{kind, title, text, bullets, icon, tag, price}]; images — картинки ИИ
    по номеру слайда (None — тематический мотив). Первый слайд всегда обложка, последний (если их больше одного) —
    призыв к действию."""
    images = list(images or [])
    total = len(slides)
    out = []
    for n, s in enumerate(slides):
        kind = "hook" if n == 0 else ("cta" if n == total - 1 and total > 1 else "point")
        data = images[n] if n < len(images) else None
        icon = s.get("icon") if s.get("icon") in ICONS else ("passport" if kind == "hook" else "check" if kind == "cta" else "document")
        if kind == "point":
            band = (_cover(data, W, BAND_H) if data else None) or _motif(W, BAND_H, country, icon, n)
            img = _point(s, n, band, lang, total)
        else:
            bg = (_cover(data, W, H) if data else None) or _motif(W, H, country, icon if kind == "hook" else "none", n)
            img = _hook(s, bg, lang, total, country) if kind == "hook" else _cta(s, n, bg, lang, total)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90, optimize=True, progressive=True)
        out.append(buf.getvalue())
    return out
