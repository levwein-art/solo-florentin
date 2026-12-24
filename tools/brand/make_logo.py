"""Логотип Solo Florentin: собирает все варианты из одного знака и названия.

Формат логотипа Visumcenter (просьба Льва, 22.12.2026): крыло-стрелка слева, два слова прописными, первое тёмное, второе
светлое. Название — Montserrat Bold (OFL) кривыми, поэтому логотип выглядит одинаково на любом устройстве.

    pip install fonttools brotli && python tools/brand/make_logo.py

Пишет app/static/logo.svg, logo-light.svg, favicon.svg, а через Chromium (если есть Playwright для Node) — PNG-иконки
расширения и app/static/apple-touch-icon.png, app/assets/mark.png."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from fontTools.misc.transform import Transform
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from app.brand import BRAND  # noqa: E402

STATIC = ROOT / "app" / "static"
GREEN = "#0f3d33"
# Градиенты «от — до»: тёмная часть знака и первого слова, светлая часть знака и второго слова.
GREENS = {"dark": ("#0b332a", "#1f7f67"), "light": ("#2f9478", "#62c0a0")}
ON_DARK = {"dark": ("#ffffff", "#ffffff"), "light": ("#7fd3b4", "#b5ead5")}
BLUES = {"dark": ("#113a8b", "#2070e0"), "light": ("#3f9ff5", "#74dcff")}  # цвета старого знака Visumcenter
PALETTE = GREENS

# Знак того же вида, что у Visumcenter: крыло-стрелка из двух лент и нижнее перо. Поле 0 0 254 254.
WING = "M3 1C90 8 250 36 250 84C250 94 245 99 236 104C170 137 115 168 55 209C105 165 137 140 137 104C137 65 70 25 3 1Z"
FOLD = "M3 1C70 22 184 55 184 95C184 125 140 150 55 209C105 165 137 140 137 104C137 65 70 25 3 1Z"
TAIL = "M242 108C170 145 110 195 37 252L112 249C135 247 147 238 160 222C190 185 215 150 242 108Z"


def grad(id_: str, stops: tuple[str, str], x1: float, y1: float, x2: float, y2: float) -> str:
    return (f'<linearGradient id="{id_}" gradientUnits="userSpaceOnUse" x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}">'
            f'<stop stop-color="{stops[0]}"/><stop offset="1" stop-color="{stops[1]}"/></linearGradient>')


def mark(pal: dict) -> str:
    dark, light = pal["dark"], pal["light"]
    tail = (dark[0], light[0]) if dark[0] != dark[1] else (dark[0], light[1])
    return (f'<defs>{grad("w", light, 60, 160, 215, 60)}{grad("f", dark, 20, 200, 175, 95)}{grad("t", tail, 60, 250, 225, 120)}</defs>'
            f'<path fill="url(#w)" d="{WING}"/><path fill="url(#f)" d="{FOLD}"/><path fill="url(#t)" d="{TAIL}"/>')


def word(text: str, size: float, x: float, baseline: float, stretch: float) -> tuple[str, float]:
    """Montserrat Bold, растянутый по ширине, как в исходном логотипе."""
    font = TTFont(Path(__file__).with_name("montserrat-latin-700-normal.woff2"))
    glyphs, cmap, k = font.getGlyphSet(), font.getBestCmap(), size / font["head"].unitsPerEm
    parts = []
    for ch in text:
        name = cmap[ord(ch)]
        pen = SVGPathPen(glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        glyphs[name].draw(TransformPen(pen, Transform(k * stretch, 0, 0, -k, x, baseline)))
        parts.append(pen.getCommands())
        x += glyphs[name].width * k * stretch
    return "".join(parts), x


def logo(pal: dict) -> str:
    first, second = BRAND.upper().split(" ", 1)
    d1, mid = word(first, 112, 300, 170, 1.22)
    d2, right = word(second, 112, mid + 12, 170, 1.22)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {right:.0f} 254" role="img" aria-label="{BRAND}">'
            f'{mark(pal)}<defs>{grad("a", pal["dark"], 300, 0, mid, 0)}{grad("b", pal["light"], mid, 0, right, 0)}</defs>'
            f'<path fill="url(#a)" d="{d1}"/><path fill="url(#b)" d="{d2}"/></svg>\n')


def main() -> None:
    (STATIC / "logo.svg").write_text(logo(PALETTE), encoding="utf-8")
    (STATIC / "logo-light.svg").write_text(logo(ON_DARK), encoding="utf-8")
    icon = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 0 262 254">{mark(PALETTE)}</svg>\n'
    (STATIC / "favicon.svg").write_text(icon, encoding="utf-8")
    light = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 0 262 254">{mark(ON_DARK)}</svg>'
    # iOS сам скругляет углы и не любит прозрачность: светлый знак на зелёном поле
    touch = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-78 -73 400 400"><rect x="-78" y="-73" width="400" height="400" '
             f'fill="{GREEN}"/>{mark(ON_DARK)}</svg>')
    jobs = [(icon, s, ROOT / "extension" / f"icon{s}.png") for s in (16, 48, 128)]
    jobs += [(icon, 128, ROOT / "extension-store" / "store-icon-128.png"),
             (touch, 180, STATIC / "apple-touch-icon.png"), (light, 224, ROOT / "app" / "assets" / "mark.png")]
    js = """const {chromium}=require('playwright');const jobs=JSON.parse(require('fs').readFileSync(process.argv[2]));
(async()=>{const b=await chromium.launch();for(const [svg,s,out] of jobs){const p=await b.newPage({viewport:{width:s,height:s}});
await p.setContent('<style>body{margin:0}svg{width:100vw;height:100vh;display:block}</style>'+svg);
await p.screenshot({path:out,omitBackground:true});await p.close();}await b.close()})()"""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "r.js").write_text(js, encoding="utf-8")
        (Path(tmp) / "j.json").write_text(json.dumps([(a, b, str(c)) for a, b, c in jobs]), encoding="utf-8")
        subprocess.run(["node", f"{tmp}/r.js", f"{tmp}/j.json"], check=True)


if __name__ == "__main__":
    main()
