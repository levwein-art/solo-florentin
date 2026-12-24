"""Маркетинг: тема или статья блога → черновик поста/карусели (ИИ) → слайды → проверка сотрудником →
Facebook-страница, Instagram, Threads (Meta Graph API и Threads API).

Тестовый режим по умолчанию (MARKETING_LIVE=0): кнопка «Опубликовать» ничего не отправляет, а записывает,
что ушло бы в каждую сеть. Посты уходят только после «Одобрить»: сразу или в назначенное время.
Картинки отдаются Meta по публичной ссылке /media/social/<токен>/<n>.jpg только у одобренных постов."""
import json
import logging
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import blog, catalog, config, imagegen, llm, slides
from .models import BlogPost, SocialPost

log = logging.getLogger("visumcenter.marketing")

CHANNELS = {"facebook": "Facebook", "instagram": "Instagram", "threads": "Threads"}
STATUSES = {"draft": "Черновик", "approved": "Одобрен", "published": "Опубликован", "failed": "Ошибка",
            "archived": "В архиве"}
MAX_SLIDES = 10  # предел карусели Instagram API
THREADS_MAX = 450  # Threads принимает до 500, но у самой границы отвечает «Invalid parameter»
THREADS_SETTLE = 30
RETRY_WAIT = 20  # Meta иногда не успевает скачать свежие слайды с первого раза
LINK_IN_BIO = {"ru": "Ссылка в профиле.", "de": "Link in der Bio.", "en": "Link in bio."}
CTA = {
    "ru": ("Оформим визу за вас", ["Заполним анкету по вашим данным", "Проверим документы и фото до подачи",
                                   "Подадим онлайн и сообщим статус"], "от {p} €", "ВИЗА"),
    "de": ("Wir erledigen Ihr Visum", ["Wir füllen den Antrag für Sie aus", "Wir prüfen Unterlagen und Foto vorab",
                                       "Wir reichen online ein und melden den Status"], "ab {p} €", "VISUM"),
    "en": ("We handle your visa", ["We fill in the application for you", "We check documents and photo first",
                                   "We submit online and keep you posted"], "from €{p}", "VISA"),
}
SLIDE_KEYS = ("title", "text", "icon", "image_prompt", "tag", "price")

# Подсказки для картинок по стране: узнаваемые, но без флагов, гербов и текста
COUNTRY_MOTIFS = {
    "russia": "Moscow skyline with Saint Basil's Cathedral domes at golden hour, or snowy birch forest, Trans-Siberian railway",
    "india": "Taj Mahal at sunrise, Jaipur pink city streets, marigold garlands, Kerala backwaters",
    "usa": "New York skyline at dusk, Golden Gate bridge in fog, desert highway in Arizona",
    "uk": "London Tower Bridge at blue hour, red double-decker bus on a rainy street, Scottish highlands",
    "china": "Great Wall in misty mountains, Shanghai skyline at night, Guilin karst river",
    "saudi-arabia": "AlUla desert rock formations, Riyadh skyline at sunset, Red Sea coast",
    "vietnam": "Ha Long Bay limestone islands, Hoi An lanterns, rice terraces in Sapa",
    "thailand": "Phi Phi island turquoise water with longtail boat, Bangkok temple roofs at sunset",
    "egypt": "Giza pyramids at sunrise, Nile felucca sailboat, Red Sea coral reef",
    "kenya": "Masai Mara savannah with acacia tree at sunset, Mount Kilimanjaro view, safari jeep",
    "cambodia": "Angkor Wat at sunrise reflected in the pond, Ta Prohm temple roots",
    "australia": "Sydney Opera House and Harbour Bridge, Uluru at dusk, Great Barrier Reef",
    "new-zealand": "Milford Sound fjord, Lake Tekapo with lupins, green rolling hills",
    "uzbekistan": "Samarkand Registan blue-tiled madrasa, Bukhara old town at sunset",
    "belarus": "Minsk old town, misty Belovezhskaya Pushcha forest",
    "kazakhstan": "Almaty with snowy Tian Shan mountains, Charyn canyon, Big Almaty Lake",
}
TOPIC_MOTIFS = (
    (("grenz", "border", "границ", "ees", "etias", "einreise", "въезд"), "modern airport border control e-gates and a traveller with a suitcase seen from behind, soft light"),
    (("pass", "паспорт", "foto", "фото"), "an open travel passport on a desk next to a camera and a coffee cup, no readable text"),
    (("flug", "flight", "рейс", "авиа", "airport", "аэропорт"), "airplane wing above clouds at sunrise"),
    (("frist", "deadline", "срок", "termin"), "calendar and a wall clock on a calm office desk, travel brochures"),
    (("gebühr", "fee", "сбор", "цена", "preis", "kosten"), "euro coins and a travel wallet on a map"),
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


# ---------- данные поста ----------

def _clean_slide(s: dict) -> dict:
    out = {k: str(s.get(k) or "").strip() for k in SLIDE_KEYS}
    out["title"], out["text"] = out["title"][:120], out["text"][:400]
    out["image_prompt"], out["tag"], out["price"] = out["image_prompt"][:600], out["tag"][:40], out["price"][:40]
    raw = s.get("bullets") or []
    if isinstance(raw, str):
        raw = raw.splitlines()
    out["bullets"] = [str(b).strip().lstrip("-•✓ ").strip()[:160] for b in raw if str(b).strip()][:4]
    out["icon"] = out["icon"] if out["icon"] in slides.ICONS else ""
    return out


def get_slides(post: SocialPost) -> list[dict]:
    try:
        data = json.loads(post.slides or "[]")
    except ValueError:
        return []
    return [_clean_slide(s) for s in data if isinstance(s, dict)][:MAX_SLIDES]


def set_slides(post: SocialPost, items: list[dict]) -> None:
    clean = [_clean_slide(s) for s in items]
    post.slides = json.dumps([s for s in clean if s["title"] or s["text"] or s["bullets"]][:MAX_SLIDES], ensure_ascii=False)


def get_channels(post: SocialPost) -> list[str]:
    return [c for c in (post.channels or "").split(",") if c in CHANNELS]


def get_results(post: SocialPost) -> dict:
    try:
        return json.loads(post.results or "{}")
    except ValueError:
        return {}


def media_dir(post: SocialPost) -> Path:
    return config.DATA_DIR / "social" / post.id


def image_path(post: SocialPost, n: int) -> Path:
    return media_dir(post) / f"{n}.jpg"


def ai_image_path(post: SocialPost, n: int) -> Path:
    return media_dir(post) / f"ai-{n}.img"


def public_url(post: SocialPost, n: int) -> str:
    return f"{config.PUBLIC_BASE_URL}/media/social/{post.media_token}/{n}.jpg"


def is_public(post: SocialPost) -> bool:
    """Meta забирает картинки по ссылке; черновики наружу не отдаём."""
    return post.status in ("approved", "published", "failed")


def hashtag_list(post: SocialPost) -> list[str]:
    tags = re.findall(r"#?([\wäöüßА-Яа-яЁё]+)", post.hashtags or "")
    return [f"#{t}" for t in tags][:30]  # больше 30 хештегов Instagram не принимает


def text_for(post: SocialPost, channel: str) -> str:
    """Подпись для конкретной сети: в Instagram ссылки не кликаются, в Threads предел 500 знаков."""
    caption, tags = (post.caption or "").strip(), " ".join(hashtag_list(post))
    if channel == "instagram":
        parts = [caption, LINK_IN_BIO.get(post.lang, LINK_IN_BIO["de"]) if post.link else "", tags]
        return "\n\n".join(p for p in parts if p)[:2200]
    if channel == "threads":
        tail = f"\n\n{post.link}" if post.link else ""
        room = THREADS_MAX - len(tail)
        body = caption if len(caption) <= room else caption[: room - 1].rstrip() + "…"
        return body + tail
    return "\n\n".join(p for p in (caption, post.link, tags) if p)


# ---------- черновик от ИИ ----------

SYSTEM_PROMPT = """You are the social media editor of a visa and document service in Frankfurt am Main.
You turn a topic or a blog article into an Instagram/Facebook carousel that people save and share.
Audience: people living in Germany (many Russian-speaking) who travel or need documents.

Structure (6 to 8 slides):
1. HOOK (slide 1): stop the scroll. A short, concrete title (max 7 words) that names the pain or the news:
   a question, a surprising fact, or "X mistakes that ...". One subline (max 90 characters) promising what the reader
   gets by swiping. A tag of 1-3 words in capitals, e.g. "E-VISA · INDIA".
2. VALUE slides (4 to 6): one idea per slide. Title max 45 characters. Then 2 to 4 bullets, each a complete, useful,
   specific statement of 40 to 110 characters (what to do, who it concerns, what to prepare, a typical mistake).
   Optional "text" (max 120 characters) as a one-line intro. No filler, no repetition between slides.
3. CTA (last slide): title max 35 characters about us doing it for them; 3 bullets with what we do; no URL.
Each slide gets "icon" (one of: passport, plane, border, calendar, document, money, clock, check, warning, globe)
and "image_prompt": an English description of ONE photo that fits the slide and the destination (landmarks,
landscapes, airports, travel scenes). Use the destination motifs given. No text, letters, flags, coats of arms,
documents with data or faces in the image prompt.

Facts: use ONLY facts from the material and the offer. Never invent fees, deadlines, numbers or rules. If something
is uncertain, write that it should be checked before travel. Calm, practical tone. No emojis on slides.
Caption: 400 to 1000 characters, hook in the first line, short paragraphs, max 2 emojis, ends with a call to action.
Hashtags: 6 to 10, relevant.
Answer with JSON only:
{"slides": [{"title": "...", "text": "...", "bullets": ["..."], "icon": "...", "image_prompt": "...", "tag": "..."}],
 "caption": "...", "hashtags": ["..."]}"""

LANG_NAMES = {"ru": "Russian", "de": "German", "en": "English"}


def motifs(country: str, topic: str) -> str:
    low = (topic or "").lower()
    parts = [COUNTRY_MOTIFS[country]] if country in COUNTRY_MOTIFS else []
    parts += [m for words, m in TOPIC_MOTIFS if any(w in low for w in words)]
    return "; ".join(parts) or "travel scenes: airport, suitcase, map, train window view"


def min_price(country: str) -> int | None:
    c = catalog.get_country(country) if country else None
    prices = [o["price"] for p in (c or {}).get("products", []) for o in p.get("options", []) if o.get("price")]
    return min(prices) if prices else None


def _parse_json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("slides"), list) or len(data["slides"]) < 2:
        return None
    return data


def ai_draft(topic: str, material: str, lang: str, offer: str, country: str = "") -> dict | None:
    if not llm.configured():
        return None
    prompt = (f"Post language: {LANG_NAMES.get(lang, lang)}.\nTopic: {topic}\n"
              f"Destination motifs for images: {motifs(country, topic + ' ' + material[:500])}\n\n"
              f"Material:\n{material[:6000]}\n\nOur offer (for the last slide and the caption):\n{offer}")
    answer = llm.complete(SYSTEM_PROMPT, [{"role": "user", "content": prompt}], max_tokens=8000, timeout=180.0)
    return _parse_json(answer) if answer else None


def _finish(slides_in: list[dict], lang: str, country: str, topic: str) -> list[dict]:
    """Дополнить черновик: тег на обложке, цена и пункты на последнем слайде, подсказки картинок."""
    lang = lang if lang in CTA else "de"
    title, bullets, price_tpl, tag_word = CTA[lang]
    out = [dict(s) for s in slides_in if isinstance(s, dict)][: MAX_SLIDES - 1]
    if not out:
        out = [{"title": topic}]
    c = catalog.get_country(country) if country else None
    if not out[0].get("tag"):
        out[0]["tag"] = f"{tag_word} · {catalog.loc(c['name'], lang).upper()}" if c else tag_word
    last = out[-1] if len(out) > 1 else None
    if last is not None and any(w in f" {(last.get('title') or '').lower()} " for w in
                                ("за вас", "für sie", "for you", " мы ", " wir ", " we ", "оформ", "erledig", "beantrag")):
        last.setdefault("bullets", [])
        last["bullets"] = last["bullets"] or bullets
    else:
        out.append({"title": title, "bullets": bullets, "icon": "check"})
    p = min_price(country)
    if p and not out[-1].get("price"):
        out[-1]["price"] = price_tpl.format(p=p)
    base = motifs(country, topic)
    for s in out:
        s.setdefault("image_prompt", "")
        if not s["image_prompt"]:
            s["image_prompt"] = base.split(";")[0]
    return out


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", text) if len(x.strip()) > 15]


def _plain_draft_from_blog(post: BlogPost) -> dict:
    """Без ИИ: обложка из заголовка, по слайду на каждую ## секцию статьи (предложения → пункты), в конце призыв."""
    out = [{"title": post.title, "text": post.description, "icon": "passport"}]
    for section in re.split(r"^## ", post.body or "", flags=re.M)[1:]:
        head, _, rest = section.partition("\n")
        sents = _sentences(blog.plain(rest))
        if head.strip() and sents and len(out) < MAX_SLIDES - 2:
            out.append({"title": head.strip()[:80], "bullets": [x[:150] for x in sents[:3]], "icon": "document"})
    return {"slides": out, "caption": post.description, "hashtags": []}


def _blog_link(post: BlogPost) -> str:
    return f"{config.PUBLIC_BASE_URL}/blog/{post.slug}"


def from_blog(db: Session, post: BlogPost, user_id: str | None = None) -> SocialPost:
    lang = post.lang
    offer = blog._offer_digest(post.country, lang)
    data = ai_draft(post.title, f"{post.title}\n{post.description}\n\n{blog.plain(post.body)}", lang, offer, post.country) \
        or _plain_draft_from_blog(post)
    sp = SocialPost(lang=lang, topic=post.title[:200], link=_blog_link(post), blog_post_id=post.id,
                    country=post.country or "", created_by=user_id)
    _apply(sp, data)
    db.add(sp)
    db.flush()
    render(db, sp, new_images=True)
    db.commit()
    return sp


def from_topic(db: Session, topic: str, lang: str, country: str = "", user_id: str | None = None) -> SocialPost:
    topic = topic.strip()[:200]
    c = catalog.get_country(country) if country else None
    link = f"{config.PUBLIC_BASE_URL}/visa/{c['key']}" if c else f"{config.PUBLIC_BASE_URL}/visa"
    data = ai_draft(topic, topic, lang, blog._offer_digest(c["key"] if c else "", lang), c["key"] if c else "") or {
        "slides": [{"title": topic, "text": "", "icon": "passport"}], "caption": topic, "hashtags": []}
    sp = SocialPost(lang=lang, topic=topic, link=link, country=c["key"] if c else "", created_by=user_id)
    _apply(sp, data)
    db.add(sp)
    db.flush()
    render(db, sp, new_images=True)
    db.commit()
    return sp


def _apply(sp: SocialPost, data: dict) -> None:
    set_slides(sp, _finish([s for s in data.get("slides", []) if isinstance(s, dict)], sp.lang, sp.country or "", sp.topic))
    sp.caption = str(data.get("caption") or "")[:2000]
    tags = data.get("hashtags") or []
    sp.hashtags = " ".join(f"#{str(t).lstrip('#')}" for t in tags if str(t).strip())[:400] if isinstance(tags, list) else str(tags)[:400]
    sp.image_prompt = motifs(sp.country or "", sp.topic)[:1000]


# ---------- картинки ----------

def render(db: Session, post: SocialPost, new_images: bool = False) -> int:
    """Нарисовать слайды заново. new_images — попросить у ИИ новые картинки для всех слайдов (если подключён).
    Картинки ИИ хранятся по номеру слайда (ai-<n>.img); без них — тематический мотив."""
    folder = media_dir(post)
    folder.mkdir(parents=True, exist_ok=True)
    items = get_slides(post) or [{"title": post.topic, "text": "", "bullets": []}]
    if new_images and imagegen.configured():
        post.has_background = True
        for n, s in enumerate(items):
            data = imagegen.generate(s.get("image_prompt") or post.image_prompt or post.topic,
                                     aspect="4:5" if n in (0, len(items) - 1) else "16:9")
            if data:
                ai_image_path(post, n).write_bytes(data)
    if not post.has_background:  # пользователь выключил картинки ИИ
        for f in folder.glob("ai-*.img"):
            f.unlink()
    images = [ai_image_path(post, n).read_bytes() if ai_image_path(post, n).exists() else None for n in range(len(items))]
    post.has_background = any(images)
    for old in folder.glob("*.jpg"):
        old.unlink()
    for n, jpg in enumerate(slides.render(items, post.lang, images, post.country or "")):
        image_path(post, n).write_bytes(jpg)
    post.image_count = len(items)
    post.updated_at = _now()
    return post.image_count


def drop_background(post: SocialPost) -> None:
    post.has_background = False


def delete_media(post: SocialPost) -> None:
    shutil.rmtree(media_dir(post), ignore_errors=True)

# ---------- публикация ----------

class MetaError(Exception):
    pass


def _graph_base() -> str:
    return f"https://graph.facebook.com/{config.META_GRAPH_VERSION}"


THREADS_BASE = "https://graph.threads.net/v1.0"
_sleep = time.sleep  # в тестах подменяется


def _call(method: str, url: str, data: dict) -> dict:
    """Один запрос к Graph/Threads API. Ошибку Meta превращаем в MetaError с её текстом (без токена)."""
    try:
        if method == "GET":
            r = httpx.get(url, params=data, timeout=60)
        else:
            r = httpx.post(url, data=data, timeout=60)
    except httpx.HTTPError as e:
        raise MetaError(f"нет связи: {type(e).__name__}") from e
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400 or "error" in body:
        err = body.get("error") or {}
        raise MetaError(f"{r.status_code}: {err.get('message') or r.text[:200]}")
    return body


def channel_ready(channel: str) -> bool:
    if channel == "facebook":
        return bool(config.META_PAGE_ID and config.META_PAGE_TOKEN)
    if channel == "instagram":
        return bool(config.META_IG_USER_ID and config.META_PAGE_TOKEN)
    if channel == "threads":
        return bool(config.THREADS_USER_ID and config.THREADS_TOKEN)
    return False


def fb_publish(page_id: str, token: str, message: str, urls: list[str]) -> str:
    """Пост на странице Facebook: одно фото или несколько (фото без публикации → пост с attached_media)."""
    base = f"{_graph_base()}/{page_id}"
    if not urls:
        return _call("POST", f"{base}/feed", {"message": message, "access_token": token})["id"]
    if len(urls) == 1:
        return _call("POST", f"{base}/photos", {"url": urls[0], "caption": message, "access_token": token})["id"]
    media = {}
    for i, u in enumerate(urls):
        pid = _call("POST", f"{base}/photos", {"url": u, "published": "false", "access_token": token})["id"]
        media[f"attached_media[{i}]"] = json.dumps({"media_fbid": pid})
    return _call("POST", f"{base}/feed", {"message": message, "access_token": token, **media})["id"]


def _wait_ready(url: str, token: str, field: str, tries: int = 10) -> None:
    for _ in range(tries):
        status = _call("GET", url, {"fields": field, "access_token": token}).get(field, "")
        if status in ("FINISHED", "PUBLISHED", ""):
            return
        if status in ("ERROR", "EXPIRED"):
            raise MetaError(f"контейнер: {status}")
        _sleep(3)
    raise MetaError("контейнер не готов, повторите позже")


def ig_publish(ig_user_id: str, token: str, caption: str, urls: list[str]) -> str:
    """Instagram: одна картинка или карусель (2–10). Без картинки Instagram пост не принимает."""
    if not urls:
        raise MetaError("Instagram: нужна хотя бы одна картинка")
    base = f"{_graph_base()}/{ig_user_id}"
    if len(urls) == 1:
        cid = _call("POST", f"{base}/media", {"image_url": urls[0], "caption": caption, "access_token": token})["id"]
    else:
        children = [_call("POST", f"{base}/media", {"image_url": u, "is_carousel_item": "true", "access_token": token})["id"]
                    for u in urls[:MAX_SLIDES]]
        cid = _call("POST", f"{base}/media", {"media_type": "CAROUSEL", "children": ",".join(children),
                                               "caption": caption, "access_token": token})["id"]
    _wait_ready(f"{_graph_base()}/{cid}", token, "status_code")
    return _call("POST", f"{base}/media_publish", {"creation_id": cid, "access_token": token})["id"]


def threads_publish(user_id: str, token: str, text: str, urls: list[str]) -> str:
    """Threads: текст, одна картинка или карусель."""
    base = f"{THREADS_BASE}/{user_id}"
    if not urls:
        cid = _call("POST", f"{base}/threads", {"media_type": "TEXT", "text": text, "access_token": token})["id"]
    elif len(urls) == 1:
        cid = _call("POST", f"{base}/threads", {"media_type": "IMAGE", "image_url": urls[0], "text": text,
                                                "access_token": token})["id"]
    else:
        children = [_call("POST", f"{base}/threads", {"media_type": "IMAGE", "image_url": u, "is_carousel_item": "true",
                                                      "access_token": token})["id"] for u in urls[:20]]
        cid = _call("POST", f"{base}/threads", {"media_type": "CAROUSEL", "children": ",".join(children), "text": text,
                                                "access_token": token})["id"]
    _wait_ready(f"{THREADS_BASE}/{cid}", token, "status")
    _sleep(THREADS_SETTLE)  # Meta советует ~30 с между контейнером и публикацией, иначе «Invalid parameter»
    return _call("POST", f"{base}/threads_publish", {"creation_id": cid, "access_token": token})["id"]


def _publish_facebook(post: SocialPost, urls: list[str]) -> str:
    return fb_publish(config.META_PAGE_ID, config.META_PAGE_TOKEN, text_for(post, "facebook"), urls)


def _publish_instagram(post: SocialPost, urls: list[str]) -> str:
    return ig_publish(config.META_IG_USER_ID, config.META_PAGE_TOKEN, text_for(post, "instagram"), urls)


def _publish_threads(post: SocialPost, urls: list[str]) -> str:
    return threads_publish(config.THREADS_USER_ID, config.THREADS_TOKEN, text_for(post, "threads"), urls)


PUBLISHERS = {"facebook": _publish_facebook, "instagram": _publish_instagram, "threads": _publish_threads}


def preview(post: SocialPost) -> dict:
    """Что именно уйдёт в каждую сеть (для тестового режима и экрана проверки)."""
    urls = [public_url(post, n) for n in range(post.image_count)]
    return {ch: {"text": text_for(post, ch), "images": urls, "ready": channel_ready(ch)} for ch in get_channels(post)}


def publish(db: Session, post: SocialPost) -> dict:
    """Отправить одобренный пост в выбранные сети. В тестовом режиме только записать, что ушло бы.
    Повтор после ошибки отправляет только в сети, где ещё не получилось."""
    if post.status not in ("approved", "failed"):
        raise ValueError("not approved")
    results = get_results(post)
    now = _now().isoformat(timespec="seconds")
    if not config.MARKETING_LIVE:
        for ch, p in preview(post).items():
            results[ch] = {"ok": True, "test": True, "at": now, "text": p["text"][:300], "images": len(p["images"])}
        post.results = json.dumps(results, ensure_ascii=False)
        db.commit()
        return results
    urls = [public_url(post, n) for n in range(post.image_count)]
    for ch in get_channels(post):
        if results.get(ch, {}).get("ok") and not results[ch].get("test"):
            continue
        if not channel_ready(ch):
            results[ch] = {"ok": False, "error": "не подключено в «Подключениях»", "at": now}
            continue
        try:
            try:
                results[ch] = {"ok": True, "id": str(PUBLISHERS[ch](post, urls)), "at": now}
            except MetaError as first:
                log.warning("marketing %s %s: %s, повтор", post.id[:8], ch, first)
                _sleep(RETRY_WAIT)
                results[ch] = {"ok": True, "id": str(PUBLISHERS[ch](post, urls)), "at": now}
        except (MetaError, KeyError) as e:
            log.error("marketing %s %s: %s", post.id[:8], ch, e)
            results[ch] = {"ok": False, "error": str(e)[:300], "at": now}
    post.results = json.dumps(results, ensure_ascii=False)
    ok = all(results.get(ch, {}).get("ok") for ch in get_channels(post))
    post.status = "published" if ok else "failed"
    if ok:
        post.published_at = _now()
    db.commit()
    return results


def publish_due(db: Session) -> int:
    """Одобренные посты, у которых наступило время. Только в рабочем режиме."""
    if not config.MARKETING_LIVE:
        return 0
    due = db.scalars(select(SocialPost).where(SocialPost.status == "approved", SocialPost.scheduled_at.is_not(None),
                                              SocialPost.scheduled_at <= _now())).all()
    for post in due:
        publish(db, post)
    return len(due)


# ---------- ежедневное ----------

def autodraft(db: Session, limit: int = 2) -> list[SocialPost]:
    """Черновики каруселей из статей блога, опубликованных за последние 3 дня и ещё без поста."""
    if not config.MARKETING_AUTODRAFT:
        return []
    used = set(db.scalars(select(SocialPost.blog_post_id).where(SocialPost.blog_post_id.is_not(None))))
    fresh = db.scalars(select(BlogPost).where(BlogPost.status == "published",
                                              BlogPost.published_at >= _now() - timedelta(days=3),
                                              BlogPost.lang.in_(config.MARKETING_LANGS))
                       .order_by(BlogPost.published_at.desc())).all()
    out = []
    for post in fresh:
        if post.id in used or len(out) >= limit * max(1, len(config.MARKETING_LANGS)):
            continue
        out.append(from_blog(db, post))
    return out


def refresh_threads_token(db: Session) -> bool:
    """Долгоживущий токен Threads действует 60 дней; продлеваем, когда осталось меньше 20."""
    from . import integrations

    if not config.THREADS_TOKEN:
        return False
    try:
        exp = _aware(datetime.fromisoformat(config.THREADS_TOKEN_EXPIRES)) if config.THREADS_TOKEN_EXPIRES else None
    except ValueError:
        exp = None
    if exp and exp - _now() > timedelta(days=20):
        return False
    try:
        data = _call("GET", "https://graph.threads.net/refresh_access_token",
                     {"grant_type": "th_refresh_token", "access_token": config.THREADS_TOKEN})
    except MetaError as e:
        log.warning("Threads: токен не продлён: %s", e)
        return False
    if not data.get("access_token"):
        return False
    integrations.set_value(db, "THREADS_TOKEN", data["access_token"])
    expires = _now() + timedelta(seconds=int(data.get("expires_in") or 60 * 86400))
    integrations.set_value(db, "THREADS_TOKEN_EXPIRES", expires.isoformat(timespec="seconds"))
    return True


def check() -> tuple[bool, str]:
    """Кнопка «Проверить» в «Подключениях»: читаем имя страницы, Instagram и Threads, ничего не публикуем."""
    parts, ok = [], True
    if not (config.META_PAGE_TOKEN or config.THREADS_TOKEN):
        return False, "Не заданы токены"
    try:
        if config.META_PAGE_ID and config.META_PAGE_TOKEN:
            d = _call("GET", f"{_graph_base()}/{config.META_PAGE_ID}", {"fields": "name", "access_token": config.META_PAGE_TOKEN})
            parts.append(f"страница «{d.get('name', '')}»")
        if config.META_IG_USER_ID and config.META_PAGE_TOKEN:
            d = _call("GET", f"{_graph_base()}/{config.META_IG_USER_ID}", {"fields": "username", "access_token": config.META_PAGE_TOKEN})
            parts.append(f"Instagram @{d.get('username', '')}")
        if config.THREADS_USER_ID and config.THREADS_TOKEN:
            d = _call("GET", f"{THREADS_BASE}/me", {"fields": "username", "access_token": config.THREADS_TOKEN})
            parts.append(f"Threads @{d.get('username', '')}")
    except MetaError as e:
        ok = False
        parts.append(f"ошибка {e}")
    mode = "рабочий режим" if config.MARKETING_LIVE else "тестовый режим"
    return ok, f"{', '.join(parts) or 'нет данных'} · {mode}"
