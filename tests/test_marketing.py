"""Маркетинг: черновики из блога и тем, слайды, проверка сотрудником, тестовый режим, публикация в Meta (моки)."""
import base64
import io
import json
import uuid
from datetime import timedelta

import pytest
from PIL import Image
from sqlalchemy import select

from app import blog, config, imagegen, llm, marketing, slides
from app.db import SessionLocal
from app.models import BlogPost, SocialPost

from .test_admin import _admin, _operator

BODY = ("Ab Januar ändert sich das E-Visum Russland. Reisende sollten die Angaben prüfen.\n\n"
        "## Was ändert sich?\n\nZusätzliche Angaben sind nötig. Der Rest bleibt gleich.\n\n"
        "## Für wen gilt das?\n\nFür alle Reisenden aus Deutschland. Weitere Details folgen.\n\n"
        "## So helfen wir\n\nWir erledigen den Antrag: [E-Visum](/visa/russia).")


def _blog_post(db, lang="de", published=True) -> BlogPost:
    p = BlogPost(lang=lang, slug=f"evisum-{uuid.uuid4().hex[:8]}", title="E-Visum Russland 2027: Was jetzt gilt",
                 description="Neue Angaben beim E-Visum Russland ab Januar.", keyword="E-Visum Russland",
                 body=BODY, country="russia", status="published" if published else "draft",
                 published_at=marketing._now() if published else None)
    db.add(p)
    db.commit()
    return p


@pytest.fixture
def no_ai(monkeypatch):
    monkeypatch.setattr(llm, "configured", lambda: False)
    monkeypatch.setattr(config, "GOOGLE_AI_API_KEY", "")
    monkeypatch.setattr(config, "MARKETING_LIVE", False)


@pytest.fixture
def meta_keys(monkeypatch):
    for k, v in {"META_PAGE_ID": "111", "META_PAGE_TOKEN": "page-tok", "META_IG_USER_ID": "222",
                 "THREADS_USER_ID": "333", "THREADS_TOKEN": "th-tok"}.items():
        monkeypatch.setattr(config, k, v)


def test_slides_are_instagram_jpegs_with_cyrillic():
    out = slides.render([{"title": "Виза в Россию: что изменилось", "text": "Коротко о главном"},
                         {"title": "Größere Änderungen", "text": "Ä Ö Ü ß " * 30},
                         {"title": "Оформим за вас", "text": ""}], "ru")
    assert len(out) == 3
    for data in out:
        img = Image.open(io.BytesIO(data))
        assert img.format == "JPEG" and img.size == (1080, 1350)
    # фон от ИИ (любого размера) обрезается до 4:5
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), (200, 120, 40)).save(buf, "PNG")
    cover = Image.open(io.BytesIO(slides.render([{"title": "T", "text": ""}], "de", buf.getvalue())[0]))
    assert cover.size == (1080, 1350)


def test_draft_from_blog_without_ai(no_ai):
    with SessionLocal() as db:
        sp = marketing.from_blog(db, _blog_post(db))
        items = marketing.get_slides(sp)
        assert items[0]["title"].startswith("E-Visum Russland")
        assert [s["title"] for s in items[1:4]] == ["Was ändert sich?", "Für wen gilt das?", "So helfen wir"]
        assert items[1]["bullets"] == ["Zusätzliche Angaben sind nötig.", "Der Rest bleibt gleich."]
        assert items[-1]["bullets"] and items[-1]["price"] == "ab 159 €"
        assert items[-1]["title"] == "So helfen wir"  # своя секция «как мы помогаем» становится призывом
        assert sp.status == "draft" and sp.image_count == len(items)
        assert all(marketing.image_path(sp, n).exists() for n in range(sp.image_count))
        assert sp.link.endswith(f"/blog/{db.get(BlogPost, sp.blog_post_id).slug}")


def test_ai_draft_is_parsed(monkeypatch):
    answer = json.dumps({"slides": [{"title": "Виза в Россию", "text": "Что важно"}, {"title": "Шаг 1", "text": "Анкета"},
                                    {"title": "Оформим за вас", "bullets": ["Анкета", "Проверка"]}],
                         "caption": "Подпись", "hashtags": ["виза", "#reisen"]})
    monkeypatch.setattr(llm, "configured", lambda: True)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "Вот JSON:\n" + answer)
    monkeypatch.setattr(config, "GOOGLE_AI_API_KEY", "")
    with SessionLocal() as db:
        sp = marketing.from_topic(db, "Электронная виза в Россию", "ru", "russia")
        items = marketing.get_slides(sp)
        assert len(items) == 3 and sp.caption == "Подпись"
        assert items[0]["tag"] == "ВИЗА · РОССИЯ" and items[-1]["price"] == "от 159 €"
        assert "Moscow" in items[1]["image_prompt"]
        assert sp.hashtags == "#виза #reisen"
        assert sp.link.endswith("/visa/russia")
    assert marketing._parse_json("no json") is None
    assert marketing._parse_json('{"slides": [{"title": "only one"}]}') is None


def test_image_generation_request_and_parse(monkeypatch):
    png = io.BytesIO()
    Image.new("RGB", (8, 10)).save(png, "PNG")
    seen = {}

    class R:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "ok"},
                                                          {"inlineData": {"data": base64.b64encode(png.getvalue()).decode()}}]}}]}

    def fake_post(url, json, timeout, headers):
        seen.update(url=url, body=json, headers=headers)
        return R()

    monkeypatch.setattr(config, "GOOGLE_AI_API_KEY", "g-key")
    monkeypatch.setattr(config, "GOOGLE_IMAGE_MODEL", "gemini-test-image")
    assert imagegen.generate("Frankfurt skyline", post=fake_post) == png.getvalue()
    assert seen["url"].endswith("/models/gemini-test-image:generateContent")
    assert seen["headers"]["x-goog-api-key"] == "g-key"
    assert seen["body"]["generationConfig"]["imageConfig"]["aspectRatio"] == "4:5"
    assert "no text" in seen["body"]["contents"][0]["parts"][0]["text"]
    monkeypatch.setattr(config, "GOOGLE_AI_API_KEY", "")
    assert imagegen.generate("x", post=fake_post) is None


def test_texts_per_network():
    sp = SocialPost(lang="ru", caption="А" * 800, hashtags="#виза reisen", link="https://soloflorentin.de/blog/x")
    th = marketing.text_for(sp, "threads")
    assert len(th) <= marketing.THREADS_MAX and th.endswith("https://soloflorentin.de/blog/x")
    ig = marketing.text_for(sp, "instagram")
    assert "https://" not in ig and marketing.LINK_IN_BIO["ru"] in ig and ig.endswith("#виза #reisen")
    assert "https://soloflorentin.de/blog/x" in marketing.text_for(sp, "facebook")


def test_staff_flow_test_mode_sends_nothing(make_session, no_ai, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("в тестовом режиме запросов в Meta быть не должно")

    monkeypatch.setattr(marketing.httpx, "post", boom)
    monkeypatch.setattr(marketing.httpx, "get", boom)
    admin = _admin(make_session)
    with SessionLocal() as db:
        bp = _blog_post(db, lang="ru")
    assert admin.c.get("/admin/marketing").status_code == 200
    r = admin.post_form("/admin/marketing/new", {"blog_post_id": bp.id}, token_from="/admin/marketing")
    assert r.status_code == 303
    with SessionLocal() as db:
        sp = db.scalar(select(SocialPost).where(SocialPost.blog_post_id == bp.id))
        pid, token = sp.id, sp.media_token
    page = admin.c.get(f"/admin/marketing/{pid}")
    assert page.status_code == 200 and "Тестовый режим" in page.text
    assert admin.c.get(f"/admin/marketing/{pid}/slide/0.jpg").headers["content-type"] == "image/jpeg"
    # черновик наружу не отдаётся
    assert admin.c.get(f"/media/social/{token}/0.jpg").status_code == 404
    form = {"action": "approve", "title_0": "Новая обложка", "text_0": "", "title_1": "Итог", "text_1": "Текст",
            "caption": "Подпись", "hashtags": "#виза", "link": "https://soloflorentin.de/visa/russia",
            "ch_instagram": "1", "ch_threads": "1", "scheduled_at": "2030-01-02T10:30"}
    assert admin.post_form(f"/admin/marketing/{pid}", form, token_from=f"/admin/marketing/{pid}").status_code == 303
    with SessionLocal() as db:
        sp = db.get(SocialPost, pid)
        assert sp.status == "approved" and sp.image_count == 2 and marketing.get_channels(sp) == ["instagram", "threads"]
        assert marketing._aware(sp.scheduled_at).hour == 9  # 10:30 во Франкфурте зимой = 09:30 UTC
    assert admin.c.get(f"/media/social/{token}/0.jpg").status_code == 200
    assert admin.c.get(f"/media/social/{token}/5.jpg").status_code == 404
    r = admin.post_form(f"/admin/marketing/{pid}", {"action": "publish"}, token_from=f"/admin/marketing/{pid}")
    assert r.status_code == 303
    with SessionLocal() as db:
        sp = db.get(SocialPost, pid)
        res = marketing.get_results(sp)
        assert sp.status == "approved" and res["instagram"]["test"] and res["threads"]["test"]
        assert marketing.publish_due(db) == 0  # по расписанию в тестовом режиме тоже ничего
    # правка одобренного возвращает в черновики
    form["action"] = "save"
    admin.post_form(f"/admin/marketing/{pid}", form, token_from=f"/admin/marketing/{pid}")
    with SessionLocal() as db:
        assert db.get(SocialPost, pid).status == "draft"


def test_operator_cannot_delete_anon_blocked(make_session, no_ai):
    admin = _admin(make_session)
    op, _, _ = _operator(make_session, admin)
    with SessionLocal() as db:
        sp = marketing.from_topic(db, "Visum für Indien", "de")
        pid = sp.id
    assert op.c.get("/admin/marketing").status_code == 200
    assert op.post_form(f"/admin/marketing/{pid}/delete", {}, token_from="/admin/marketing").status_code in (403, 404)
    anon = make_session()
    assert anon.c.get("/admin/marketing").status_code in (303, 401, 403, 404)
    assert admin.post_form(f"/admin/marketing/{pid}/delete", {}, token_from="/admin/marketing").status_code == 303
    with SessionLocal() as db:
        assert db.get(SocialPost, pid) is None


def _approved(db, n_slides=3) -> SocialPost:
    sp = SocialPost(lang="de", topic="T", caption="Text", link="https://soloflorentin.de/blog/t",
                    channels="facebook,instagram,threads", status="approved")
    marketing.set_slides(sp, [{"title": f"S{i}", "text": ""} for i in range(n_slides)])
    db.add(sp)
    db.flush()
    marketing.render(db, sp)
    db.commit()
    return sp


def test_live_publish_carousel_to_all_networks(monkeypatch, no_ai, meta_keys):
    monkeypatch.setattr(config, "MARKETING_LIVE", True)
    monkeypatch.setattr(marketing, "_sleep", lambda s: None)
    calls = []

    def fake(method, url, data):
        calls.append((method, url, dict(data)))
        if method == "GET":
            return {"status_code": "FINISHED", "status": "FINISHED"}
        return {"id": f"id{len(calls)}"}

    monkeypatch.setattr(marketing, "_call", fake)
    with SessionLocal() as db:
        sp = _approved(db)
        res = marketing.publish(db, sp)
        assert all(r["ok"] for r in res.values()) and sp.status == "published" and sp.published_at
    urls = [c for c in calls if c[0] == "POST"]
    fb = [c for c in urls if "graph.facebook.com" in c[1] and "/111/" in c[1]]
    assert sum(1 for c in fb if c[2].get("published") == "false") == 3 and fb[-1][1].endswith("/111/feed")
    assert "attached_media[2]" in fb[-1][2]
    ig = [c for c in urls if "/222/" in c[1]]
    assert sum(1 for c in ig if c[2].get("is_carousel_item") == "true") == 3
    assert any(c[2].get("media_type") == "CAROUSEL" for c in ig) and ig[-1][1].endswith("/222/media_publish")
    assert all(c[2]["image_url"].startswith(f"{config.PUBLIC_BASE_URL}/media/social/{sp.media_token}/")
               for c in ig if "image_url" in c[2])
    th = [c for c in urls if "graph.threads.net" in c[1]]
    assert th[-1][1].endswith("/333/threads_publish") and any(c[2].get("media_type") == "CAROUSEL" for c in th)


def test_failed_network_is_retried_alone(monkeypatch, no_ai, meta_keys):
    monkeypatch.setattr(config, "MARKETING_LIVE", True)
    monkeypatch.setattr(marketing, "_sleep", lambda s: None)
    state = {"threads_down": True, "calls": []}

    def fake(method, url, data):
        state["calls"].append(url)
        if "threads" in url and state["threads_down"]:
            raise marketing.MetaError("500: Threads down")
        return {"status_code": "FINISHED", "status": "FINISHED"} if method == "GET" else {"id": "x1"}

    monkeypatch.setattr(marketing, "_call", fake)
    with SessionLocal() as db:
        sp = _approved(db, n_slides=1)
        res = marketing.publish(db, sp)
        assert sp.status == "failed" and not res["threads"]["ok"] and res["facebook"]["ok"]
        assert sum(1 for u in state["calls"] if "threads" in u) == 2  # одна попытка и один повтор
        state.update(threads_down=False, calls=[])
        marketing.publish(db, sp)
        assert sp.status == "published"
        assert state["calls"] and all("threads" in u for u in state["calls"])


def test_scheduled_publish_and_autodraft(monkeypatch, no_ai, meta_keys):
    monkeypatch.setattr(config, "MARKETING_LIVE", True)
    monkeypatch.setattr(marketing, "_sleep", lambda s: None)
    monkeypatch.setattr(marketing, "_call", lambda m, u, d: {"status_code": "FINISHED", "status": "FINISHED", "id": "z"})
    with SessionLocal() as db:
        due = _approved(db, 1)
        due.scheduled_at = marketing._now() - timedelta(minutes=1)
        later = _approved(db, 1)
        later.scheduled_at = marketing._now() + timedelta(days=1)
        db.commit()
        assert marketing.publish_due(db) >= 1
        db.refresh(due), db.refresh(later)
        assert due.status == "published" and later.status == "approved"
        monkeypatch.setattr(config, "MARKETING_LANGS", ["ru"])
        bp = _blog_post(db, lang="ru")
        _blog_post(db, lang="en")  # не наш язык соцсетей
        made = marketing.autodraft(db)
        assert bp.id in {m.blog_post_id for m in made} and all(m.lang == "ru" for m in made)
        assert bp.id not in {m.blog_post_id for m in marketing.autodraft(db)}  # второй раз не дублирует


def test_threads_token_refresh(monkeypatch):
    from app import integrations

    saved = {}
    monkeypatch.setattr(config, "THREADS_TOKEN", "old")
    monkeypatch.setattr(config, "THREADS_TOKEN_EXPIRES", (marketing._now() + timedelta(days=50)).isoformat())
    monkeypatch.setattr(integrations, "set_value", lambda db, k, v, user_id=None: saved.__setitem__(k, v))
    monkeypatch.setattr(marketing, "_call", lambda m, u, d: {"access_token": "new", "expires_in": 5184000})
    assert marketing.refresh_threads_token(None) is False and not saved
    monkeypatch.setattr(config, "THREADS_TOKEN_EXPIRES", (marketing._now() + timedelta(days=5)).isoformat())
    assert marketing.refresh_threads_token(None) is True and saved["THREADS_TOKEN"] == "new"


def test_integrations_page_has_meta_and_google(make_session):
    admin = _admin(make_session)
    page = admin.c.get("/admin/integrations").text
    assert "Meta · Facebook, Instagram, Threads" in page and "Google AI" in page
    assert "Маркетинг" in admin.c.get("/admin").text


def test_blog_plain_is_used():
    assert "##" not in blog.plain("## Kopf\n\nText")


def test_first_image_fetch_error_is_retried(monkeypatch, no_ai, meta_keys):
    """Meta не скачала свежие слайды с первого раза: повторяем сами, пост выходит."""
    monkeypatch.setattr(config, "MARKETING_LIVE", True)
    monkeypatch.setattr(marketing, "_sleep", lambda s: None)
    seen = {"fb": 0}

    def fake(method, url, data):
        if method == "GET":
            return {"status_code": "FINISHED", "status": "FINISHED"}
        if "/111/photos" in url:
            seen["fb"] += 1
            if seen["fb"] == 1:
                raise marketing.MetaError("400: Missing or invalid image file")
        return {"id": "ok"}

    monkeypatch.setattr(marketing, "_call", fake)
    with SessionLocal() as db:
        sp = _approved(db, n_slides=1)
        res = marketing.publish(db, sp)
        assert res["facebook"]["ok"] and sp.status == "published"
