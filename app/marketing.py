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
THREADS_MAX = 500
LINK_IN_BIO = {"ru": "Ссылка в профиле.", "de": "Link in der Bio.", "en": "Link in bio."}
CTA = {
    "ru": ("Оформим за вас", "Анкета, проверка документов и подача онлайн. Пишите нам или заходите на сайт."),
    "de": ("Wir erledigen das für Sie", "Antrag, Prüfung der Unterlagen und Einreichung online. Schreiben Sie uns."),
    "en": ("We handle it for you", "Application, document check and submission online. Message us or visit our site."),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


# ---------- данные поста ----------

def get_slides(post: SocialPost) -> list[dict]:
    try:
        data = json.loads(post.slides or "[]")
    except ValueError:
        return []
    return [{"title": str(s.get("title", ""))[:120], "text": str(s.get("text", ""))[:400]}
            for s in data if isinstance(s, dict)][:MAX_SLIDES]


def set_slides(post: SocialPost, items: list[dict]) -> None:
    clean = [{"title": (s.get("title") or "").strip()[:120], "text": (s.get("text") or "").strip()[:400]} for s in items]
    post.slides = json.dumps([s for s in clean if s["title"] or s["text"]][:MAX_SLIDES], ensure_ascii=False)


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

SYSTEM_PROMPT = """You write social media posts (Instagram/Facebook carousel + Threads) for a visa and document
service in Frankfurt am Main, Germany. Audience: people living in Germany who travel or need documents.
Rules:
- Use ONLY facts from the material given. Do not invent fees, deadlines, numbers or rules. If something is uncertain, advise checking before travel.
- Practical and calm, no hype, no emojis spam (max 2 emojis in the caption, none on slides).
- Slides: 5 to 7. Slide 1 is the hook (title up to 60 characters, text up to 90). Middle slides: one idea each (title up to 50, text up to 180). Last slide: how we help, with a call to action (no URL on slides).
- Caption: 300 to 900 characters, short paragraphs, ends with a call to action.
- Hashtags: 5 to 10, relevant, in the post language or common German/English travel tags.
- image_prompt: in English, describes ONE background photo/illustration for the cover that fits the topic. No text, no flags, no documents, no faces.
Answer with JSON only:
{"slides": [{"title": "...", "text": "..."}], "caption": "...", "hashtags": ["..."], "image_prompt": "..."}"""

LANG_NAMES = {"ru": "Russian", "de": "German", "en": "English"}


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


def ai_draft(topic: str, material: str, lang: str, offer: str) -> dict | None:
    if not llm.configured():
        return None
    prompt = (f"Post language: {LANG_NAMES.get(lang, lang)}.\nTopic: {topic}\n\nMaterial:\n{material[:6000]}\n\n"
              f"Our offer (for the last slide and the caption):\n{offer}")
    answer = llm.complete(SYSTEM_PROMPT, [{"role": "user", "content": prompt}], max_tokens=2000, timeout=90.0)
    return _parse_json(answer) if answer else None


def _plain_draft_from_blog(post: BlogPost) -> dict:
    """Без ИИ: обложка из заголовка, по слайду на каждую ## секцию статьи, в конце — призыв."""
    out = [{"title": post.title, "text": post.description}]
    for section in re.split(r"^## ", post.body or "", flags=re.M)[1:]:
        head, _, rest = section.partition("\n")
        first = re.split(r"(?<=[.!?])\s", blog.plain(rest).strip(), maxsplit=1)[0]
        if head.strip() and len(out) < MAX_SLIDES - 1:
            out.append({"title": head.strip()[:80], "text": first[:180]})
    out.append({"title": CTA[post.lang if post.lang in CTA else "de"][0], "text": CTA[post.lang if post.lang in CTA else "de"][1]})
    return {"slides": out, "caption": post.description, "hashtags": [], "image_prompt": post.keyword or post.title}


def _blog_link(post: BlogPost) -> str:
    return f"{config.PUBLIC_BASE_URL}/blog/{post.slug}"


def from_blog(db: Session, post: BlogPost, user_id: str | None = None) -> SocialPost:
    lang = post.lang
    offer = blog._offer_digest(post.country, lang)
    data = ai_draft(post.title, f"{post.title}\n{post.description}\n\n{blog.plain(post.body)}", lang, offer) \
        or _plain_draft_from_blog(post)
    sp = SocialPost(lang=lang, topic=post.title[:200], link=_blog_link(post), blog_post_id=post.id, created_by=user_id)
    _apply(sp, data)
    db.add(sp)
    db.flush()
    render(db, sp, new_background=True)
    db.commit()
    return sp


def from_topic(db: Session, topic: str, lang: str, country: str = "", user_id: str | None = None) -> SocialPost:
    topic = topic.strip()[:200]
    c = catalog.get_country(country) if country else None
    link = f"{config.PUBLIC_BASE_URL}/visa/{c['key']}" if c else f"{config.PUBLIC_BASE_URL}/visa"
    data = ai_draft(topic, topic, lang, blog._offer_digest(c["key"] if c else "", lang)) or {
        "slides": [{"title": topic, "text": ""}, {"title": CTA[lang][0], "text": CTA[lang][1]}],
        "caption": topic, "hashtags": [], "image_prompt": topic}
    sp = SocialPost(lang=lang, topic=topic, link=link, created_by=user_id)
    _apply(sp, data)
    db.add(sp)
    db.flush()
    render(db, sp, new_background=True)
    db.commit()
    return sp


def _apply(sp: SocialPost, data: dict) -> None:
    set_slides(sp, [s for s in data.get("slides", []) if isinstance(s, dict)])
    sp.caption = str(data.get("caption") or "")[:2000]
    tags = data.get("hashtags") or []
    sp.hashtags = " ".join(f"#{str(t).lstrip('#')}" for t in tags if str(t).strip())[:400] if isinstance(tags, list) else str(tags)[:400]
    sp.image_prompt = str(data.get("image_prompt") or "")[:1000]


# ---------- картинки ----------

def render(db: Session, post: SocialPost, new_background: bool = False) -> int:
    """Нарисовать слайды заново. new_background — попросить у ИИ новый фон обложки (если подключён)."""
    folder = media_dir(post)
    folder.mkdir(parents=True, exist_ok=True)
    bg_file = folder / "bg.img"
    if new_background:
        data = imagegen.generate(post.image_prompt or post.topic)
        if data:
            bg_file.write_bytes(data)
            post.has_background = True
    if not post.has_background:
        bg_file.unlink(missing_ok=True)
    background = bg_file.read_bytes() if post.has_background and bg_file.exists() else None
    for old in folder.glob("*.jpg"):
        old.unlink()
    items = get_slides(post) or [{"title": post.topic, "text": ""}]
    for n, jpg in enumerate(slides.render(items, post.lang, background)):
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


def _publish_facebook(post: SocialPost, urls: list[str]) -> str:
    base, token = f"{_graph_base()}/{config.META_PAGE_ID}", config.META_PAGE_TOKEN
    message = text_for(post, "facebook")
    if len(urls) == 1:
        return _call("POST", f"{base}/photos", {"url": urls[0], "caption": message, "access_token": token})["id"]
    media = {}
    for i, u in enumerate(urls):  # фото без публикации, затем один пост со всеми фото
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


def _publish_instagram(post: SocialPost, urls: list[str]) -> str:
    base, token = f"{_graph_base()}/{config.META_IG_USER_ID}", config.META_PAGE_TOKEN
    caption = text_for(post, "instagram")
    if len(urls) == 1:
        cid = _call("POST", f"{base}/media", {"image_url": urls[0], "caption": caption, "access_token": token})["id"]
    else:
        children = [_call("POST", f"{base}/media", {"image_url": u, "is_carousel_item": "true", "access_token": token})["id"]
                    for u in urls]
        cid = _call("POST", f"{base}/media", {"media_type": "CAROUSEL", "children": ",".join(children),
                                               "caption": caption, "access_token": token})["id"]
    _wait_ready(f"{_graph_base()}/{cid}", token, "status_code")
    return _call("POST", f"{base}/media_publish", {"creation_id": cid, "access_token": token})["id"]


def _publish_threads(post: SocialPost, urls: list[str]) -> str:
    base, token = f"{THREADS_BASE}/{config.THREADS_USER_ID}", config.THREADS_TOKEN
    text = text_for(post, "threads")
    if len(urls) == 1:
        cid = _call("POST", f"{base}/threads", {"media_type": "IMAGE", "image_url": urls[0], "text": text,
                                                "access_token": token})["id"]
    else:
        children = [_call("POST", f"{base}/threads", {"media_type": "IMAGE", "image_url": u, "is_carousel_item": "true",
                                                      "access_token": token})["id"] for u in urls]
        cid = _call("POST", f"{base}/threads", {"media_type": "CAROUSEL", "children": ",".join(children), "text": text,
                                                "access_token": token})["id"]
    _wait_ready(f"{THREADS_BASE}/{cid}", token, "status")
    return _call("POST", f"{base}/threads_publish", {"creation_id": cid, "access_token": token})["id"]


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
