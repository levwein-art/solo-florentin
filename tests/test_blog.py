"""Автоблог: разбор лент, выжимка, статья от ИИ, проверка сотрудником, публичные страницы и SEO."""
import json
import uuid
from datetime import datetime, timezone
from email.utils import format_datetime

from sqlalchemy import select

from app import blog, config, llm
from app.db import SessionLocal
from app.models import BlogItem, BlogPost

from .test_admin import _admin

RSS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>T</title>
<item><title>Russland: neue Regeln für das E-Visum ab Januar</title><link>https://news.example/{tag}/1</link>
<pubDate>{date}</pubDate>
<description><![CDATA[<p>Russland ändert die Regeln für das E-Visum. Reisende aus Deutschland müssen ab Januar zusätzliche Angaben machen. Das Konsulat in Frankfurt informiert auf seiner Website. Das Wetter war schön.</p>]]></description>
<source url="https://zeitung.example">Beispiel-Zeitung</source></item>
<item><title>Fußball: Ergebnisse vom Wochenende</title><link>https://news.example/{tag}/2</link>
<description>Alle Tore im Überblick.</description></item>
<item><title>Ohne Link</title><description>visum</description></item>
<item><title>Altes Visum-Thema aus 2020</title><link>https://news.example/{tag}/old</link><pubDate>Mon, 21 Dec 2020 08:00:00 +0000</pubDate><description>Visum alt.</description></item>
</channel></rss>"""

NOW = format_datetime(datetime.now(timezone.utc))

ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>A</title>
<entry><title>ETIAS start date confirmed</title><link href="https://atom.example/{tag}/etias"/>
<updated>2026-12-20T10:00:00Z</updated><summary>The EU confirmed when ETIAS travel authorisation becomes mandatory.</summary></entry>
</feed>"""

ARTICLE = """TITLE: E-Visum Russland 2027: Was Reisende jetzt wissen müssen
DESCRIPTION: E-Visum Russland: Ab Januar gelten neue Angaben für Reisende aus Deutschland. Was sich ändert, wer betroffen ist und was jetzt zu tun ist.
KEYWORD: E-Visum Russland
---
Ab Januar ändert sich das E-Visum Russland für Reisende aus Deutschland. Laut Beispiel-Zeitung sind zusätzliche Angaben nötig.

## Was ändert sich beim E-Visum Russland?

""" + ("Reisende sollten die Angaben vor dem Antrag sorgfältig prüfen und Unterlagen bereithalten. " * 45) + """

- Antrag rechtzeitig stellen
- Angaben prüfen

## So helfen wir

Wir erledigen den Antrag für Sie: [E-Visum Russland beantragen](/visa/russia). <script>alert(1)</script>
"""


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _feeds(tag: str):
    aa = {"response": {"lastModified": 1, "4711": {
        "lastModified": 1797800000, "title": "Indien: Reise- und Sicherheitshinweise", "countryCode": "IN",
        "countryName": "Indien", "warning": False, "partialWarning": True}, "999": {
        "lastModified": 1797800000, "title": "Fremdland", "countryCode": "ZZ", "countryName": "Fremdland"}}}

    def get(url: str) -> bytes:
        if "auswaertiges-amt" in url:
            return json.dumps(aa).encode()
        if "schengenvisainfo" in url:
            return ATOM.replace("{tag}", tag).encode()
        if "Visum+Russland" in url:
            return RSS.replace("{tag}", tag).replace("{date}", NOW).encode()
        raise RuntimeError("offline")
    return get


def test_text_helpers():
    text = blog.clean_text("<p>Das Visum f&uuml;r Russland.</p><p>Es regnet heute sehr stark in Berlin.</p>")
    assert text == "Das Visum für Russland. Es regnet heute sehr stark in Berlin."
    assert blog.score("Neue Visum-Regeln") >= 3 and blog.score("Fußballergebnisse") == 0
    assert blog.score("ESTA für die USA") >= 3 and blog.score("Start von ETIAS verschoben") >= 3
    # испанское «esta», «Beta», «Kaffees» — не наши темы
    assert blog.score('Mourinho: "Esta victoria es importante"') == 0 and blog.score("Beta-Version des Kaffees") == 0
    s = blog.summarize("Erster Satz ohne Thema hier drin. Das Visum wird teurer ab Januar 2027. " * 10, max_chars=200)
    assert len(s) <= 200 and "Visum" in s
    assert blog.detect_country("Neue Regeln für Russland und russische Visa") == "russia"
    assert blog.detect_country("Wetter in Paris") == ""
    assert blog.slugify("Виза в Россию: что нового?") == "viza-v-rossiyu-chto-novogo"
    assert blog.slugify("Einreise nach Großbritannien") == "einreise-nach-grossbritannien"


def test_parse_feeds_and_entity_bomb():
    rss = blog.parse_feed(RSS.replace("{tag}", "x").replace("{date}", NOW).encode())
    assert [e["title"] for e in rss][:2] == ["Russland: neue Regeln für das E-Visum ab Januar", "Fußball: Ergebnisse vom Wochenende"]
    assert len(rss) == 3 and rss[0]["source_name"] == "Beispiel-Zeitung" and rss[0]["published"].year >= 2026
    atom = blog.parse_feed(ATOM.replace("{tag}", "x").encode())
    assert atom[0]["url"] == "https://atom.example/x/etias" and "ETIAS" in atom[0]["text"]
    bomb = b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><rss><channel><item><title>&b;</title></item></channel></rss>'
    assert blog.parse_feed(bomb) == []


def test_fetch_stores_relevant_news_once():
    tag = _tag()
    with SessionLocal() as db:
        res = blog.fetch(db, _feeds(tag))
        assert res["gnews-einreise"] == -1  # ошибка одной ленты не ломает остальные
        assert res["gnews-visum-russland"] == 3 and res["schengenvisainfo"] == 1
        items = {i.url: i for i in db.scalars(select(BlogItem).where(BlogItem.url.contains(tag)))}
        ru = items[f"https://news.example/{tag}/1"]
        assert ru.status == "new" and ru.country == "russia" and ru.source_name == "Beispiel-Zeitung"
        assert "Wetter" not in ru.summary and len(ru.summary) <= 600
        assert items[f"https://news.example/{tag}/2"].status == "skipped"  # футбол — не наша тема
        assert items[f"https://news.example/{tag}/old"].status == "skipped"  # старая новость
        aa = db.scalars(select(BlogItem).where(BlogItem.source == "aa-travelwarning")).all()
        assert any(i.country == "india" for i in aa) and not any("Fremdland" in i.title for i in aa)
        again = blog.fetch(db, _feeds(tag))
        assert again["gnews-visum-russland"] == 0 and again["aa-travelwarning"] == 0


def test_markdown_is_safe():
    out = blog.to_html("## Titel\n\nText **fett** [gut](/visa/russia) [ext](https://a.example) "
                       "[bad](javascript:alert(1)) <img src=x onerror=1>\n\n- eins\n- zwei")
    assert "<h2>Titel</h2>" in out and "<strong>fett</strong>" in out and '<a href="/visa/russia">gut</a>' in out
    assert 'rel="nofollow noopener"' in out and "javascript:" not in out and "<img" not in out
    assert "<ul><li>eins</li><li>zwei</li></ul>" in out


def _item(db, tag: str) -> BlogItem:
    it = BlogItem(source="gnews-visum-russland", source_name="Beispiel-Zeitung", url=f"https://news.example/{tag}",
                  title="Russland: neue Regeln für das E-Visum", summary="Russland ändert das E-Visum.",
                  country="russia", score=6)
    db.add(it)
    db.commit()
    return it


def test_create_posts_needs_ai(monkeypatch):
    with SessionLocal() as db:
        item = _item(db, _tag())
        assert blog.create_posts(db, item) == [] and item.status == "new"
        monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test")
        prompts = []

        def fake(system, messages, **kw):
            prompts.append(messages[0]["content"])
            return ARTICLE
        monkeypatch.setattr(llm, "complete", fake)
        posts = blog.create_posts(db, item)
        assert [p.lang for p in posts] == list(blog.LANGS) and item.status == "used"
        assert len({p.group_id for p in posts}) == 1 and len({p.slug for p in posts}) == 3
        assert all(p.status == "draft" for p in posts)  # без проверки сотрудником на сайт не попадает
        assert "URL der Quelle" not in prompts[0] and "/visa/russia" in prompts[0] and "Beispiel-Zeitung" in prompts[0] and "Visum Russland" in prompts[0]
        assert blog.seo_score(posts[0]) >= 90


def test_staff_publishes_and_site_shows(make_session, monkeypatch):
    tag = _tag()
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(llm, "complete", lambda *a, **k: ARTICLE)
    with SessionLocal() as db:
        posts = blog.create_posts(db, _item(db, tag))
        de = next(p for p in posts if p.lang == "de")
        ru = next(p for p in posts if p.lang == "ru")
    anon = make_session().c
    assert anon.get(f"/blog/{de.slug}").status_code == 404  # черновик посетителям не виден
    assert de.slug not in anon.get("/sitemap.xml").text

    admin = _admin(make_session)
    page = admin.c.get("/admin/blog").text
    assert de.title in page
    edit = admin.c.get(f"/admin/blog/{de.id}").text
    assert "SEO:" in edit and "&lt;script&gt;" in edit  # предпросмотр экранирован
    r = admin.post_form(f"/admin/blog/{de.id}", {"action": "publish", "title": de.title, "description": de.description,
                                                  "keyword": de.keyword, "body": de.body, "country": "russia"},
                        token_from=f"/admin/blog/{de.id}")
    assert r.status_code == 303
    admin.post_form(f"/admin/blog/{ru.id}", {"action": "publish", "title": "Электронная виза в Россию: что нового",
                                             "description": ru.description, "keyword": ru.keyword, "body": ru.body,
                                             "country": "russia"}, token_from=f"/admin/blog/{ru.id}")

    html = anon.get(f"/blog/{de.slug}?lang=de").text
    assert de.title in html and '<link rel="canonical"' in html and '"@type": "BlogPosting"' in html
    assert 'href="/visa/russia"' in html and "<script>alert(1)</script>" not in html
    assert f'hreflang="ru" href="{config.PUBLIC_BASE_URL}/blog/{ru.slug}"' in html
    # переключение языка на странице статьи ведёт к переводу
    r = anon.get(f"/blog/{de.slug}?lang=ru", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/blog/{ru.slug}"
    assert de.title in anon.get("/blog?lang=de").text and de.title not in anon.get("/blog?lang=en").text
    assert f"/blog/{de.slug}" in anon.get("/sitemap.xml").text

    admin.post_form(f"/admin/blog/{de.id}", {"action": "unpublish"}, token_from=f"/admin/blog/{de.id}")
    assert anon.get(f"/blog/{de.slug}").status_code == 404


def test_operator_cannot_delete_and_anon_has_no_admin(make_session):
    anon = make_session().c
    assert anon.get("/admin/blog", follow_redirects=False).status_code in (303, 404)
    r = anon.post("/admin/blog/fetch", follow_redirects=False)
    assert r.status_code in (303, 403, 404)


def test_run_daily_respects_limit(monkeypatch):
    tag = _tag()
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(llm, "complete", lambda *a, **k: ARTICLE)
    monkeypatch.setitem(blog.CFG, "daily_articles", 0)
    with SessionLocal() as db:
        res = blog.run_daily(db, _feeds(tag))
        assert res["written"] == 0
    monkeypatch.setattr(config, "BLOG_FETCH", False)
    with SessionLocal() as db:
        assert blog.run_daily(db, _feeds(tag)) == {"skipped": "BLOG_FETCH=0"}


def test_robots_and_sitemap(make_session):
    c = make_session().c
    robots = c.get("/robots.txt").text
    assert "Disallow: /admin" in robots and "Disallow: /cabinet" in robots and "Sitemap:" in robots
    sm = c.get("/sitemap.xml")
    assert sm.headers["content-type"].startswith("application/xml")
    assert f"{config.PUBLIC_BASE_URL}/visa/russia" in sm.text and f"{config.PUBLIC_BASE_URL}/blog" in sm.text
    for lang in ("de", "ru", "en"):
        page = c.get(f"/blog?lang={lang}")
        assert page.status_code == 200 and "[[" not in page.text


def test_related_headlines_feed_the_prompt(monkeypatch):
    tag = _tag()
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test")
    prompts = []
    monkeypatch.setattr(llm, "complete", lambda s, m, **k: prompts.append(m[0]["content"]) or ARTICLE)
    with SessionLocal() as db:
        other = BlogItem(source="gnews-einreise", source_name="Thailandsun", url=f"https://n.example/{tag}/th1",
                         title=f"Thailand beschließt Einreisegebühr - 450 Baht {tag}", country="thailand", score=6)
        item = BlogItem(source="gnews-einreise", source_name="Reisereporter", url=f"https://n.example/{tag}/th2",
                        title="Thailand führt Einreisegebühr ein", country="thailand", score=6)
        db.add_all([other, item])
        db.commit()
        blog.create_posts(db, item)
    assert f"450 Baht {tag}" in prompts[0] and "/visa/thailand" in prompts[0]
