"""Логотип Solo Florentin: собирает все варианты из одного знака и названия.

Знак: флорентийская арка-проход, в ней купол и солнце; вместе они же — силуэт путешественника, как на фото в паспорте.
Название — шрифт Marcellus (OFL) кривыми, поэтому логотип выглядит одинаково на любом устройстве.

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
GREEN, RED, WHITE = "#0f3d33", "#f0593f", "#ffffff"

ARCH = "M6 60V30a26 26 0 0 1 52 0V60Z"
DOME = "M17 60C17 48 24 40.5 32 36C40 40.5 47 48 47 60Z"
RIBS = "M26 60C26 52.500 28.500 46.500 32 42C35.500 46.500 38 52.500 38 60"


def mark(arch: str, dome: str) -> str:
    return (f'<path fill="{arch}" d="{ARCH}"/><circle cx="32" cy="24.500" r="7" fill="{RED}"/>'
            f'<path fill="{dome}" d="{DOME}"/>'
            f'<path fill="none" stroke="{arch}" stroke-width="1.900" stroke-linejoin="round" d="{RIBS}"/>')


def word(text: str, size: float, x: float, baseline: float, tracking: float) -> tuple[str, float]:
    font = TTFont(Path(__file__).with_name("marcellus-latin-400-normal.woff2"))
    glyphs, cmap, k = font.getGlyphSet(), font.getBestCmap(), size / font["head"].unitsPerEm
    parts = []
    for ch in text:
        name = cmap[ord(ch)]
        pen = SVGPathPen(glyphs, ntos=lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
        glyphs[name].draw(TransformPen(pen, Transform(k, 0, 0, -k, x, baseline)))
        parts.append(pen.getCommands())
        x += glyphs[name].width * k + tracking * size
    return "".join(parts), x - tracking * size


def logo(ink: str, arch: str, dome: str) -> str:
    # знак 52×56 (без полей) слева, прописные по высоте от плеча арки до основания
    d, right = word(BRAND.upper(), 35, 70, 45.5, .045)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="6 4 {right - 6:.0f} 56" role="img" aria-label="{BRAND}">'
            f'{mark(arch, dome)}<path fill="{ink}" stroke="{ink}" stroke-width=".5" d="{d}"/></svg>\n')


def main() -> None:
    (STATIC / "logo.svg").write_text(logo(GREEN, GREEN, WHITE), encoding="utf-8")
    (STATIC / "logo-light.svg").write_text(logo(WHITE, WHITE, GREEN), encoding="utf-8")
    icon = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="4 3 56 58">{mark(GREEN, WHITE)}</svg>\n'
    (STATIC / "favicon.svg").write_text(icon, encoding="utf-8")
    light = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="6 4 52 56">{mark(WHITE, GREEN)}</svg>'
    # iOS сам скругляет углы и не любит прозрачность: белый знак на зелёном поле
    touch = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-14 -14 92 92"><rect x="-14" y="-14" width="92" height="92" '
             f'fill="{GREEN}"/>{mark(WHITE, GREEN)}</svg>')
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
