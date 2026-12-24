"""Картинки для соцсетей через Google Gemini (Nano Banana): только фон/иллюстрация без текста.
Текст на слайды накладывает app/slides.py, поэтому в DE/RU нет опечаток и стиль одинаковый.
Без GOOGLE_AI_API_KEY функция возвращает None, и слайды рисуются в фирменных цветах."""
import base64
import logging

import httpx

from . import config

log = logging.getLogger("visumcenter.imagegen")
API = "https://generativelanguage.googleapis.com/v1beta"

STYLE = (" Style: calm, premium editorial photo or clean illustration, natural light, deep navy and soft blue tones, "
         "plenty of empty space in the lower half for text. Strictly no text, no letters, no numbers, no logos, "
         "no watermarks, no real people's faces, no national coats of arms, no passports or documents with readable data.")


def configured() -> bool:
    return bool(config.GOOGLE_AI_API_KEY)


def generate(prompt: str, aspect: str = "4:5", post=httpx.post) -> bytes | None:
    """Одна картинка (PNG/JPEG байты) или None: ключа нет, сеть, фильтр безопасности, неожиданный ответ."""
    if not configured() or not prompt.strip():
        return None
    body = {"contents": [{"parts": [{"text": prompt.strip()[:1500] + STYLE}]}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": aspect}}}
    try:
        r = post(f"{API}/models/{config.GOOGLE_IMAGE_MODEL}:generateContent", json=body, timeout=120.0,
                 headers={"x-goog-api-key": config.GOOGLE_AI_API_KEY})
        if r.status_code >= 400:
            log.error("Gemini image: %s %s", r.status_code, r.text[:300])
            return None
        for cand in r.json().get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                data = (part.get("inlineData") or part.get("inline_data") or {}).get("data")
                if data:
                    return base64.b64decode(data)
        log.warning("Gemini image: в ответе нет картинки")
    except (httpx.HTTPError, ValueError) as e:
        log.error("Gemini image: %s", e)
    return None


def check(get=httpx.get) -> tuple[bool, str]:
    """Для кнопки «Проверить»: ключ принят и выбранная модель есть в списке моделей."""
    if not configured():
        return False, "Не задан API key"
    r = get(f"{API}/models", params={"pageSize": 1000}, headers={"x-goog-api-key": config.GOOGLE_AI_API_KEY}, timeout=15)
    if r.status_code >= 400:
        return False, f"ошибка {r.status_code}"
    names = [m.get("name", "").removeprefix("models/") for m in r.json().get("models", [])]
    if config.GOOGLE_IMAGE_MODEL in names:
        return True, f"Ключ принят, модель {config.GOOGLE_IMAGE_MODEL} доступна"
    images = [n for n in names if "image" in n][:6]
    return False, "Ключ принят, но модели нет. Доступны: " + (", ".join(images) or "нет моделей картинок")
