"""PNG из make_orbit.js → app/static/orbit/*.webp. python tools/brand/pack_orbit.py [папка с PNG]"""
import sys
from pathlib import Path

from PIL import Image

SRC = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/orbit")
OUT = Path(__file__).resolve().parents[2] / "app/static/orbit"
OUT.mkdir(exist_ok=True)
for f in sorted(SRC.glob("*.png")):
    size = (1600, 720) if f.stem.endswith("-wide") else (720, 900)
    Image.open(f).convert("RGB").resize(size, Image.LANCZOS).save(OUT / f"{f.stem}.webp", quality=80, method=6)
