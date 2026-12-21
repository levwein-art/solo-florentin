"""Слайды карусели 1080×1350 (4:5, формат Instagram) из текста: фирменный фон или фон от ИИ + наш текст.

Текст рисуем сами (шрифт Inter, кириллица и умлауты), поэтому он всегда без ошибок и одинаково оформлен.
JPEG — единственный формат, который принимает Instagram API."""
import io
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

W, H = 1080, 1350
PAD = 84
FONTS = Path(__file__).resolve().parent / "assets" / "fonts"
BRAND = (16, 42, 82)
BRAND_DEEP = (11, 31, 63)
ACCENT = (79, 177, 243)
MUTED = (185, 200, 220)
WHITE = (255, 255, 255)

SWIPE = {"ru": "Листайте →", "de": "Wischen →", "en": "Swipe →"}


@lru_cache(maxsize=16)
def _font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / ("Inter-Bold.otf" if bold else "Inter-Regular.otf")), size)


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
        lines.append(line)
    return [ln for ln in lines if ln is not None]


def _fit(draw, text: str, bold: bool, size: int, min_size: int, width: int, max_lines: int):
    """Самый крупный кегль, при котором текст влезает в max_lines строк."""
    while True:
        font = _font(bold, size)
        lines = _wrap(draw, text, font, width)
        if len(lines) <= max_lines or size <= min_size:
            return font, lines[:max_lines]
        size -= 4


def _brand_background() -> Image.Image:
    img = Image.new("RGB", (W, H), BRAND_DEEP)
    top = Image.new("RGB", (W, H), BRAND)
    mask = Image.linear_gradient("L").resize((W, H))
    img = Image.composite(img, top, mask)
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse((W - 520, -260, W + 300, 560), fill=120)
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    return Image.composite(Image.new("RGB", (W, H), ACCENT), img, glow)


def _photo_background(data: bytes) -> Image.Image:
    src = Image.open(io.BytesIO(data)).convert("RGB")
    scale = max(W / src.width, H / src.height)
    src = src.resize((round(src.width * scale), round(src.height * scale)), Image.LANCZOS)
    left, top = (src.width - W) // 2, (src.height - H) // 2
    img = src.crop((left, top, left + W, top + H))
    # затемнение снизу, чтобы белый текст читался на любой картинке
    shade = Image.linear_gradient("L").resize((W, H)).point(lambda v: int(70 + v * 0.62))
    return Image.composite(Image.new("RGB", (W, H), BRAND_DEEP), img, shade)


def host() -> str:
    return urlparse(config.PUBLIC_BASE_URL).netloc or "soloflorentin.de"


def render(slides: list[dict], lang: str, background: bytes | None = None) -> list[bytes]:
    """Нарисовать все слайды. slides: [{"title", "text"}]. Первый — обложка, последний — призыв к действию."""
    base = None
    if background:
        try:
            base = _photo_background(background)
        except Exception:  # noqa: BLE001 — битая картинка: рисуем фирменный фон
            base = None
    if base is None:
        base = _brand_background()
    total = len(slides)
    out = []
    for i, s in enumerate(slides):
        img = base.copy() if (i == 0 or background is None) else _brand_background()
        d = ImageDraw.Draw(img)
        d.text((PAD, PAD), config.OFFICE["name"].upper(), font=_font(True, 30), fill=ACCENT)
        if total > 1:
            num = f"{i + 1}/{total}"
            d.text((W - PAD - d.textlength(num, font=_font(False, 30)), PAD), num, font=_font(False, 30), fill=MUTED)
        width = W - 2 * PAD
        title, text = (s.get("title") or "").strip(), (s.get("text") or "").strip()
        if i == 0:
            tfont, tlines = _fit(d, title, True, 92, 56, width, 5)
            bfont, blines = _fit(d, text, False, 40, 30, width, 4)
        else:
            tfont, tlines = _fit(d, title, True, 68, 44, width, 4)
            bfont, blines = _fit(d, text, False, 42, 30, width, 9)
        tl, bl = int(tfont.size * 1.18), int(bfont.size * 1.42)
        block = len(tlines) * tl + (36 + len(blines) * bl if text else 0)
        y = H - 210 - block if i == 0 else max(PAD + 150, (H - block) // 2 - 40)
        if i > 0:
            d.rectangle((PAD, y - 40, PAD + 96, y - 32), fill=ACCENT)
        for ln in tlines:
            d.text((PAD, y), ln, font=tfont, fill=WHITE)
            y += tl
        if text:
            y += 36
            for ln in blines:
                d.text((PAD, y), ln, font=bfont, fill=(230, 237, 246))
                y += bl
        foot = _font(False, 30)
        d.text((PAD, H - PAD - 30), host(), font=foot, fill=MUTED)
        if i < total - 1:
            hint = SWIPE.get(lang, SWIPE["de"])
            d.text((W - PAD - d.textlength(hint, font=_font(True, 30)), H - PAD - 30), hint, font=_font(True, 30), fill=WHITE)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90, optimize=True, progressive=True)
        out.append(buf.getvalue())
    return out
