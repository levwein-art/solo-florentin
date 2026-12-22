"""Кинокадры направлений через Gemini (ключ и модель — из админки «Подключения → Google AI»).

Запускать там, где есть ключ, то есть на сервере, в контейнере app:
    git show origin/<ветка>:tools/brand/gen_images.py | docker compose exec -T -u 0 app python - [страна ...]
Пишет app/static/_gen/<страна>.jpg внутри контейнера. Готовые кадры лежат в репозитории: app/static/img/."""
import base64
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

sys.path.insert(0, "/srv")
from app import config, integrations  # noqa: E402
from app.db import SessionLocal  # noqa: E402

STYLE = (" Cinematic film still, shot on 35mm anamorphic lens, photorealistic, epic scale, volumetric light and atmospheric haze, "
         "colour grade with deep teal-green shadows and warm amber highlights, rich contrast, fine film grain. Vertical composition, "
         "landmark in the upper two thirds, the lower quarter darker and calm. No text, no letters, no logos, no watermark, "
         "no recognisable faces.")
SCENES = {
    "usa": "Golden Gate Bridge at sunrise, towers rising out of a sea of fog, seen from the Marin headlands",
    "uk": "Big Ben and Westminster Bridge at blue hour after rain, wet reflections, warm street lamps, light mist on the Thames",
    "india": "Taj Mahal at dawn, soft golden mist over the reflecting pool, a few birds in flight",
    "russia": "Saint Basil's Cathedral in Moscow on a winter evening, gentle snowfall, glowing warm windows, wet cobblestones",
    "china": "Great Wall of China winding over misty mountain ridges at sunrise, watchtower in the foreground",
    "egypt": "Pyramids of Giza at sunset, low sun behind dust haze, a distant small camel caravan crossing the dunes",
    "vietnam": "Ha Long Bay at sunrise, limestone karsts in layered mist, one traditional junk boat with ochre sails",
    "thailand": "Wat Arun temple in Bangkok at dusk seen across the Chao Phraya river, golden lights and reflections, long-tail boat",
    "saudi-arabia": "Hegra rock tombs in AlUla, monumental carved sandstone facade at golden hour, desert, starry sky beginning",
    "kenya": "Savannah at sunrise with a lone acacia tree, elephants in silhouette, Mount Kilimanjaro far in the haze",
    "cambodia": "Angkor Wat at dawn, towers mirrored in the lotus pond, pink and amber sky, light mist",
    "australia": "Sydney Opera House and harbour at golden hour, dramatic clouds, sunlit sails",
    "new-zealand": "Milford Sound with Mitre Peak at dawn, low clouds, mirror-calm dark water, waterfall",
    "uzbekistan": "Registan square in Samarkand at blue hour, turquoise tiled portals and domes lit by warm light",
    "belarus": "Mir Castle in Belarus on an autumn morning, red brick towers reflected in the lake, mist and golden trees",
    "kazakhstan": "Charyn Canyon in Kazakhstan at sunset, layered red rock walls, tiny lone traveller on the rim for scale",
}


def one(key: str) -> str:
    body = {"contents": [{"parts": [{"text": SCENES[key] + "." + STYLE}]}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "4:5"}}}
    try:
        r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{config.GOOGLE_IMAGE_MODEL}:generateContent",
                       json=body, timeout=180, headers={"x-goog-api-key": config.GOOGLE_AI_API_KEY})
    except httpx.HTTPError as e:
        return f"{key}: {type(e).__name__}"
    if r.status_code != 200:
        return f"{key}: {r.status_code} {r.text[:260]}"
    for cand in r.json().get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            data = (part.get("inlineData") or {}).get("data")
            if data:
                out = Path("/srv/app/static/_gen")
                out.mkdir(exist_ok=True)
                raw = base64.b64decode(data)
                (out / f"{key}.jpg").write_bytes(raw)
                return f"{key}: ok {len(raw) // 1024} KB"
    return f"{key}: нет картинки"


if __name__ == "__main__":
    with SessionLocal() as db:
        integrations.refresh(db)
    print("model", config.GOOGLE_IMAGE_MODEL, "key", bool(config.GOOGLE_AI_API_KEY))
    with ThreadPoolExecutor(4) as pool:
        for line in pool.map(one, sys.argv[1:] or list(SCENES)):
            print(line, flush=True)
