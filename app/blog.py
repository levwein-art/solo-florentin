"""Автоблог: новости из лент → выжимка (Python) → своя статья (ИИ) → проверка сотрудником → сайт.

Источники и темы — services/_blog.yaml. Чужой текст на сайт не попадает: из новости храним заголовок,
выжимку в несколько предложений и ссылку; статью ИИ пишет своими словами и ссылается на источник.
Каждая статья ведёт на нашу услугу (страница страны /visa/<key> или каталог /visa).
"""
import html
import json
import logging
import re
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import catalog, config, i18n, llm
from .models import BlogItem, BlogPost

log = logging.getLogger("visumcenter.blog")

CFG = yaml.safe_load((Path(__file__).resolve().parent.parent / "services" / "_blog.yaml").read_text(encoding="utf-8"))
SOURCES = {s["key"]: s for s in CFG["sources"]}
LANGS = i18n.SUPPORTED
MAX_FEED_BYTES = 3 * 1024 * 1024
MAX_NEWS_AGE_DAYS = 14  # Google News отдаёт и старые статьи: о них не пишем, это уже не новости
USER_AGENT = "SoloFlorentinBlogBot/1.0 (+news digest; respects robots)"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime | None) -> datetime | None:
    if d is not None and d.tzinfo is None:
        return d.replace(tzinfo=timezone.utc)
    return d


# ---------- текст: очистка, выжимка, темы, страна ----------

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def clean_text(raw: str) -> str:
    """HTML из ленты → обычный текст (теги убраны, сущности раскрыты)."""
    text = _TAG.sub(" ", raw or "")
    return _WS.sub(" ", html.unescape(text)).strip()


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+(?=[A-ZА-ЯЁÄÖÜ0-9«\"„])", text)
    return [p.strip() for p in parts if len(p.strip()) > 25]


def _topic_hit(topic: dict, text: str, low: str) -> bool:
    if any(w in low for w in topic.get("words", [])):
        return True
    return any(re.search(rf"(?<![\w-]){re.escape(a)}(?![\w-])", text) for a in topic.get("acronyms", []))


def score(text: str) -> int:
    low = text.lower()
    return sum(t["weight"] for t in CFG["topics"] if _topic_hit(t, text, low))


def summarize(text: str, max_sentences: int = 3, max_chars: int = 600) -> str:
    """Экстрактивная выжимка: самые «тематические» предложения в исходном порядке, не длиннее max_chars."""
    sents = _sentences(text)
    if not sents:
        return text[:max_chars]
    ranked = sorted(range(len(sents)), key=lambda i: (-score(sents[i]), i))[:max_sentences]
    out = ""
    for i in sorted(ranked):
        if len(out) + len(sents[i]) + 1 > max_chars:
            break
        out = f"{out} {sents[i]}".strip()
    return out or sents[0][:max_chars]


# Как страны называют в новостях, помимо названий из каталога (родительный падеж, жители и т. п.)
_ALIASES = {
    "russia": ["russland", "russisch", "russen", "russia", "russian", "росси", "русск"],
    "usa": ["usa", "vereinigte staaten", "united states", "u.s.", "сша", "америк"],
    "uk": ["großbritannien", "vereinigtes königreich", "united kingdom", "britain", "british", "великобритан", "uk eta"],
    "india": ["indien", "india", "индия", "индии"],
    "china": ["china", "chinese", "китай", "кита"],
    "belarus": ["belarus", "weißrussland", "беларус", "белорус"],
}


def detect_country(text: str) -> str:
    low = f" {text.lower()} "
    best, hits = "", 0
    for c in catalog.COUNTRIES:
        names = [n.lower() for n in (c["name"].values() if isinstance(c["name"], dict) else [c["name"]])]
        words = set(names) | set(_ALIASES.get(c["key"], []))
        n = sum(low.count(w) for w in words if len(w) > 2)
        if n > hits:
            best, hits = c["key"], n
    return best


# ---------- ленты ----------

def _child_text(el: ET.Element, *names: str) -> str:
    for child in el:
        tag = child.tag.rsplit("}", 1)[-1].lower()
        if tag in names and (child.text or "").strip():
            return child.text.strip()
    return ""


def _date(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        return _aware(parsedate_to_datetime(raw))
    except (TypeError, ValueError):
        pass
    try:
        return _aware(datetime.fromisoformat(raw.replace("Z", "+00:00")))
    except ValueError:
        return None


def parse_feed(data: bytes) -> list[dict]:
    """RSS 2.0 и Atom → [{title, url, text, published, source_name}]. Внешние сущности XML не раскрываются."""
    if b"<!ENTITY" in data[:4096]:
        return []  # защита от XML-бомб: нормальные ленты сущностей не объявляют
    root = ET.fromstring(data)
    out = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1].lower()
        if tag not in ("item", "entry"):
            continue
        url = _child_text(el, "link")
        if not url:  # Atom: <link href="..."/>
            for child in el:
                if child.tag.rsplit("}", 1)[-1].lower() == "link" and child.get("href"):
                    url = child.get("href")
                    break
        if not url.startswith(("https://", "http://")):
            continue
        src = ""
        for child in el:
            if child.tag.rsplit("}", 1)[-1].lower() == "source":
                src = (child.text or "").strip()
        out.append({
            "title": clean_text(_child_text(el, "title"))[:400],
            "url": url[:1000],
            "text": clean_text(_child_text(el, "encoded", "description", "summary", "content")),
            "published": _date(_child_text(el, "pubdate", "published", "updated", "date")),
            "source_name": src[:120],
        })
    return out


def parse_aa(data: bytes, since: datetime | None) -> list[dict]:
    """Открытые данные МИД ФРГ: изменения Reise- und Sicherheitshinweise по нашим странам."""
    ours = {c["iso"]: c["key"] for c in catalog.COUNTRIES if c.get("iso")}
    resp = json.loads(data).get("response", {})
    out = []
    for key, v in resp.items():
        if not isinstance(v, dict) or v.get("countryCode") not in ours:
            continue
        changed = datetime.fromtimestamp(int(v.get("lastModified") or 0), tz=timezone.utc)
        if since and changed <= since:
            continue
        flags = [n for n in ("warning", "partialWarning", "situationWarning", "situationPartWarning") if v.get(n)]
        out.append({
            "title": f"{v.get('title', '')} (aktualisiert {changed:%d.%m.%Y})"[:400],
            "url": f"{SOURCES['aa-travelwarning']['url']}/{key}#{int(changed.timestamp())}",
            "text": (f"Das Auswärtige Amt hat die Reise- und Sicherheitshinweise für {v.get('countryName', '')} "
                     f"aktualisiert. Hinweise: {', '.join(flags) or 'keine Reisewarnung'}."),
            "published": changed,
            "source_name": "Auswärtiges Amt",
            "country": ours[v["countryCode"]],
        })
    return out


def _http_get(url: str) -> bytes:
    import httpx

    with httpx.Client(timeout=20.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        with client.stream("GET", url) as r:
            r.raise_for_status()
            buf = b""
            for chunk in r.iter_bytes():
                buf += chunk
                if len(buf) > MAX_FEED_BYTES:
                    raise ValueError("feed too large")
            return buf


def fetch(db: Session, http_get=_http_get) -> dict[str, int]:
    """Забрать все ленты. Вернуть {source: сколько новых новостей сохранили}. Ошибка одной ленты не мешает другим."""
    result = {}
    seen = set(db.scalars(select(BlogItem.url)))
    min_score = CFG.get("min_score", 1)
    for src in CFG["sources"]:
        try:
            data = http_get(src["url"])
            if src["kind"] == "aa":
                last = db.scalar(select(func.max(BlogItem.published_at)).where(BlogItem.source == src["key"]))
                # первый запуск: только изменения последних 14 дней, а не вся история
                entries = parse_aa(data, _aware(last) or _now() - timedelta(days=14))
            else:
                entries = parse_feed(data)
        except Exception as e:  # noqa: BLE001 — сеть, формат, лимиты
            log.warning("blog feed %s failed: %s", src["key"], e)
            result[src["key"]] = -1
            continue
        new = 0
        for e in entries[:50]:
            if e["url"] in seen or not e["title"]:
                continue
            full = f"{e['title']}. {e['text']}"
            pts = score(full) + (3 if src["kind"] == "aa" else 0)
            stale = e["published"] is not None and e["published"] < _now() - timedelta(days=MAX_NEWS_AGE_DAYS)
            seen.add(e["url"])
            db.add(BlogItem(
                source=src["key"], source_name=e.get("source_name") or src["name"], url=e["url"], title=e["title"], lang=src.get("lang", "de"),
                summary=summarize(e["text"]) if e["text"] else "",
                country=e.get("country") or detect_country(full), score=pts,
                status="new" if pts >= min_score and not stale else "skipped",
                published_at=e["published"],
            ))
            new += 1
        db.commit()
        result[src["key"]] = new
    return result


# ---------- статья ----------

_TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                     ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
                      "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"]))


def slugify(text: str) -> str:
    low = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    low = "".join(_TRANSLIT.get(ch, ch) for ch in low)
    low = unicodedata.normalize("NFKD", low).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", low).strip("-")
    return slug[:90].rstrip("-") or "artikel"


def unique_slug(db: Session, base: str) -> str:
    slug, n = base, 2
    while db.scalar(select(BlogPost.id).where(BlogPost.slug == slug)):
        slug = f"{base}-{n}"
        n += 1
    return slug


LANG_NAMES = {"de": "Deutsch", "ru": "Russisch (русский)", "en": "Englisch"}


def _offer_digest(country_key: str, lang: str) -> str:
    c = catalog.get_country(country_key) if country_key else None
    if not c:
        return f"Unser Visa-Katalog: {config.PUBLIC_BASE_URL}/visa"
    lines = [f"Land: {catalog.loc(c['name'], lang)} — Seite {config.PUBLIC_BASE_URL}/visa/{c['key']}"]
    for p in c["products"]:
        prices = [o["price"] for o in p.get("options", []) if o.get("price")]
        lines.append(f"- {catalog.loc(p['title'], lang)}" + (f" (ab {min(prices)} €)" if prices else " (Preis auf Anfrage)"))
    return "\n".join(lines)


SYSTEM_PROMPT = """Du schreibst Blogartikel für einen Visa- und Dokumentenservice in Frankfurt am Main.
Regeln:
- Schreibe einen EIGENEN, neuen Text. Kopiere keine Sätze aus der Quelle, höchstens ein kurzes Zitat (unter 15 Wörtern) in Anführungszeichen.
- Nur Fakten aus der Zusammenfassung der Quelle und aus unserem Angebot. Nichts erfinden: keine Zahlen, Fristen, Gebühren oder Regeln, die dort nicht stehen. Wenn etwas unklar ist, schreibe, dass Leser es vor der Reise prüfen sollten.
- Nutzen für Reisende: Was ändert sich, für wen, was ist jetzt zu tun.
- SEO: ein Hauptsuchbegriff im Titel, in der Beschreibung, im ersten Absatz und in einer Zwischenüberschrift; natürlich, ohne Keyword-Stuffing.
- Länge 450–700 Wörter. Format: einfaches Markdown — Absätze, Zwischenüberschriften mit ##, Listen mit "- ", **fett**. Keine Tabellen, kein HTML.
- PFLICHT: Am Ende ein Abschnitt (## …) mit Hinweis auf unseren Service und dem Link aus dem Angebot als Markdown-Link [Text](URL). Das ist der einzige Link im Artikel.
- Nenne die Quelle(n) im Text mit Namen, aber ohne Link (der Link steht automatisch unter dem Artikel).
- Weitere Schlagzeilen anderer Medien zum selben Thema dürfen als Fakten genutzt werden (mit Namen des Mediums).
- Der Hauptsuchbegriff (KEYWORD) steht wörtlich im Titel, in DESCRIPTION, im ersten Absatz und in einer ##-Zwischenüberschrift.
Antworte genau in diesem Format:
TITLE: <Titel, max. 65 Zeichen>
DESCRIPTION: <Meta-Beschreibung, 120–155 Zeichen>
KEYWORD: <Hauptsuchbegriff>
---
<Artikel in Markdown, ohne den Titel als Überschrift>"""


def _parse_answer(text: str) -> dict | None:
    head, sep, body = text.partition("\n---")
    if not sep:
        return None
    fields = {}
    for line in head.splitlines():
        k, _, v = line.partition(":")
        if k.strip().upper() in ("TITLE", "DESCRIPTION", "KEYWORD"):
            fields[k.strip().lower()] = v.strip().strip('"')
    body = body.lstrip("-\n").strip()
    if not fields.get("title") or len(body) < 300:
        return None
    return {"title": fields["title"][:200], "description": fields.get("description", "")[:320],
            "keyword": fields.get("keyword", "")[:120], "body": body}


def related_headlines(db: Session, item: BlogItem, limit: int = 8) -> list[str]:
    """Заголовки других изданий о той же стране за 14 дней. У Google News в ленте нет текста, только
    заголовок, поэтому факты (сумма сбора, дата) часто есть лишь в заголовках разных СМИ."""
    if not item.country:
        return []
    since = _now() - timedelta(days=MAX_NEWS_AGE_DAYS)
    rows = db.scalars(select(BlogItem).where(BlogItem.country == item.country, BlogItem.id != item.id,
                                             BlogItem.fetched_at >= since, BlogItem.score >= CFG.get("min_score", 1))
                      .order_by(BlogItem.published_at.desc()).limit(limit)).all()
    return [f"{r.title} ({fmt_date(r.published_at)})" for r in rows]


def fmt_date(d: datetime | None) -> str:
    return d.strftime("%d.%m.%Y") if d else "?"


def write_article(item: BlogItem, lang: str, issues: list[str] | None = None,
                  related: list[str] | None = None) -> dict | None:
    """Одна статья на одном языке через Claude. None — ИИ не настроен или ответ не годится."""
    if not llm.configured():
        return None
    source = item.source_name or SOURCES.get(item.source, {}).get("name", item.source)
    prompt = (
        f"Sprache des Artikels: {LANG_NAMES.get(lang, lang)}.\n"
        f"Suchbegriffe, unter denen wir gefunden werden wollen (passende auswählen): {', '.join(CFG['seo_keywords'].get(lang, []))}\n\n"
        f"Quelle: {source}\nTitel der Meldung: {item.title}\n"
        f"Datum der Meldung: {fmt_date(item.published_at)}\n"
        f"Zusammenfassung der Meldung: {item.summary or '(keine, nur die Schlagzeile)'}\n"
        + (f"Weitere Schlagzeilen zum selben Land:\n- " + "\n- ".join(related) + "\n" if related else "")
        + "\n"
        f"Unser Angebot:\n{_offer_digest(item.country, lang)}\n"
    )
    if issues:
        prompt += "\nVerbessere den Artikel, diese SEO-Prüfungen sind fehlgeschlagen:\n- " + "\n- ".join(issues)
    answer = llm.complete(SYSTEM_PROMPT, [{"role": "user", "content": prompt}], max_tokens=8000, timeout=180.0)
    return _parse_answer(answer) if answer else None


def create_posts(db: Session, item: BlogItem) -> list[BlogPost]:
    """Статья по новости на всех языках сайта (одна группа). Пустой список — ИИ не смог."""
    group, posts = None, []
    related = related_headlines(db, item)
    for lang in LANGS:
        art = write_article(item, lang, related=related)
        if not art:
            continue
        post = BlogPost(lang=lang, slug=unique_slug(db, slugify(art["title"])), title=art["title"],
                        description=art["description"], keyword=art["keyword"], body=art["body"],
                        country=item.country, source_name=item.source_name or SOURCES.get(item.source, {}).get("name", ""),
                        source_url=item.url, item_id=item.id)
        if group:
            post.group_id = group
        db.add(post)
        db.flush()
        group = post.group_id
        posts.append(post)
    if posts:
        item.status = "used"
        if config.BLOG_AUTOPUBLISH:
            for p in posts:
                if seo_score(p) >= 70:
                    publish(p, None)
    db.commit()
    return posts


def rewrite(db: Session, post: BlogPost) -> bool:
    """Переписать статью с учётом проваленных SEO-проверок. Источник берём из исходной новости."""
    item = db.get(BlogItem, post.item_id) if post.item_id else None
    if item is None:
        return False
    issues = [msg for ok, msg in seo_checks(post) if not ok]
    art = write_article(item, post.lang, issues or None, related=related_headlines(db, item))
    if not art:
        return False
    post.title, post.description, post.keyword, post.body = art["title"], art["description"], art["keyword"], art["body"]
    post.updated_at = _now()
    db.commit()
    return True


def publish(post: BlogPost, user_id: str | None) -> None:
    post.status = "published"
    post.published_at = post.published_at or _now()
    post.published_by = user_id
    post.updated_at = _now()


def pick_items(db: Session, limit: int) -> list[BlogItem]:
    """Лучшие свежие новости: выше балл, есть наша страна, новее."""
    if limit <= 0:
        return []
    since = _now() - timedelta(days=7)
    rows = db.scalars(select(BlogItem).where(BlogItem.status == "new", BlogItem.fetched_at >= since)).all()
    rows.sort(key=lambda i: (i.score + (3 if i.country else 0), _aware(i.published_at) or _aware(i.fetched_at)), reverse=True)
    chosen, countries = [], set()
    for it in rows:  # не две статьи про одну страну в один день
        if it.country and it.country in countries:
            continue
        chosen.append(it)
        countries.add(it.country)
        if len(chosen) >= limit:
            break
    return chosen


def run_daily(db: Session, http_get=_http_get) -> dict:
    """Раз в день: забрать ленты, написать до daily_articles статей (черновики), почистить старые новости."""
    if not config.BLOG_FETCH:
        return {"skipped": "BLOG_FETCH=0"}
    fetched = fetch(db, http_get)
    written = 0
    if llm.configured():
        day = _now().replace(hour=0, minute=0, second=0, microsecond=0)
        today = db.scalar(select(func.count(func.distinct(BlogPost.group_id))).where(BlogPost.created_at >= day)) or 0
        for item in pick_items(db, max(0, CFG.get("daily_articles", 2) - today)):
            if create_posts(db, item):
                written += 1
    old = _now() - timedelta(days=CFG.get("keep_items_days", 60))
    for it in db.scalars(select(BlogItem).where(BlogItem.status != "used", BlogItem.fetched_at < old)):
        db.delete(it)
    db.commit()
    return {"fetched": fetched, "written": written}


# ---------- вывод: Markdown → HTML, SEO-проверки ----------

_LINK = re.compile(r"\[([^\]]{1,200})\]\(([^)\s]{1,500})\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _inline(text: str) -> str:
    """Экранировать, потом разрешить **жирный** и ссылки только на http(s) и на наш сайт."""
    out = html.escape(text, quote=True)
    out = _BOLD.sub(r"<strong>\1</strong>", out)

    def link(m: re.Match) -> str:
        label, url = m.group(1), html.unescape(m.group(2))
        base = config.PUBLIC_BASE_URL
        if url.startswith(base):
            url = url[len(base):] or "/"
        if url.startswith("/") and not url.startswith("//"):
            return f'<a href="{html.escape(url)}">{label}</a>'
        if url.startswith("https://") or url.startswith("http://"):
            return f'<a href="{html.escape(url)}" rel="nofollow noopener" target="_blank">{label}</a>'
        return label

    return _LINK.sub(link, out)


def to_html(md: str) -> str:
    """Упрощённый Markdown статьи: ##/### заголовки, абзацы, списки «- », **жирный**, [ссылки](url). Всё прочее — текст."""
    blocks, para, items = [], [], []

    def flush():
        if para:
            blocks.append(f"<p>{_inline(' '.join(para))}</p>")
            para.clear()
        if items:
            blocks.append("<ul>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for raw in (md or "").splitlines():
        line = raw.strip()
        if not line:
            flush()
        elif line.startswith("### "):
            flush()
            blocks.append(f"<h3>{_inline(line[4:])}</h3>")
        elif line.startswith("## ") or line.startswith("# "):
            flush()
            blocks.append(f"<h2>{_inline(line.lstrip('#').strip())}</h2>")
        elif line.startswith(("- ", "* ")):
            if para:
                blocks.append(f"<p>{_inline(' '.join(para))}</p>")
                para.clear()
            items.append(line[2:])
        else:
            if items:
                flush()
            para.append(line)
    flush()
    return "\n".join(blocks)


def plain(md: str) -> str:
    return clean_text(to_html(md))


def seo_checks(post: BlogPost) -> list[tuple[bool, str]]:
    """Простые проверки, как у SEO-плагинов. Сообщения — для сотрудника (по-русски) и для ИИ при переписывании."""
    kw = (post.keyword or "").lower().strip()
    body = post.body or ""
    text = plain(body).lower()
    first = plain(body.split("\n\n", 1)[0]).lower()
    heads = " ".join(l.lower() for l in body.splitlines() if l.startswith("#"))
    words = len(text.split())
    links = _LINK.findall(body)
    internal = [u for _, u in links if u.startswith("/") or u.startswith(config.PUBLIC_BASE_URL) or "/visa" in u]
    return [
        (bool(kw), "Задан главный поисковый запрос (KEYWORD)"),
        (30 <= len(post.title) <= 65, f"Заголовок 30–65 символов (сейчас {len(post.title)})"),
        (bool(kw) and kw in post.title.lower(), "Запрос есть в заголовке"),
        (120 <= len(post.description) <= 160, f"Описание 120–160 символов (сейчас {len(post.description)})"),
        (bool(kw) and kw in post.description.lower(), "Запрос есть в описании"),
        (bool(kw) and kw in first, "Запрос есть в первом абзаце"),
        (bool(kw) and kw in heads, "Запрос есть в подзаголовке"),
        (words >= 400, f"Не меньше 400 слов (сейчас {words})"),
        (bool(internal), "Есть ссылка на нашу услугу"),
        (body.count("\n## ") + body.startswith("## ") >= 2, "Не меньше двух подзаголовков ##"),
    ]


def seo_score(post: BlogPost) -> int:
    checks = seo_checks(post)
    return round(100 * sum(ok for ok, _ in checks) / len(checks))


def translations(db: Session, post: BlogPost) -> list[BlogPost]:
    return list(db.scalars(select(BlogPost).where(BlogPost.group_id == post.group_id, BlogPost.status == "published")))
