"""Демо-приложение для Meta на meta.<домен>: маршрутизация по домену, вход, публикация, удаление данных."""
import base64
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import config, marketing, metaapp
from app.db import SessionLocal
from app.main import app
from app.models import MetaConnection

from .conftest import csrf_from

META = "meta.testserver"


@pytest.fixture
def meta_client():
    c = TestClient(app, base_url=f"http://{META}", follow_redirects=False)
    yield c
    c.close()


@pytest.fixture
def keys(monkeypatch):
    for k, v in {"META_APP_ID": "app1", "META_APP_SECRET": "sec1", "THREADS_APP_ID": "th1", "THREADS_APP_SECRET": "sec2"}.items():
        monkeypatch.setattr(config, k, v)


def _signed(payload: dict, secret: str) -> str:
    def b64(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).decode().rstrip("=")
    body = b64(json.dumps(payload).encode())
    return b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()) + "." + body


def test_pages_only_on_meta_host(meta_client):
    for path, text in (("/", "Continue with Facebook"), ("/privacy", "Privacy Policy"), ("/terms", "Terms of Service"),
                       ("/data-deletion", "How to delete your data"), ("/impressum", "Angaben gemäß § 5 DDG"),
                       ("/datenschutz", "Datenschutz")):
        r = meta_client.get(path)
        assert r.status_code == 200 and text in r.text, path
    main = TestClient(app, follow_redirects=False)
    assert main.get("/_meta/privacy").status_code == 404
    assert "Solo Florentin" in main.get("/").text  # основной сайт не задет
    # Impressum тот же, что на основном сайте
    imp_main = main.get("/impressum").text
    imp_meta = meta_client.get("/impressum").text
    for line in ("SOLO FLORENTIN Showbusiness- und Verlagsgesellschaft mbH", "Geschäftsführer: Lev Weinberg"):
        assert line in imp_main and line in imp_meta
    assert "SOLO FLORENTIN" in meta_client.get("/privacy").text


def test_facebook_login_publish_and_disconnect(meta_client, keys, monkeypatch):
    calls = []

    def fake(method, url, data):
        calls.append((method, url, dict(data)))
        if url.endswith("/oauth/access_token"):
            return {"access_token": "long" if data.get("grant_type") == "fb_exchange_token" else "short"}
        if url.endswith("/me"):
            return {"id": "fbuser1", "name": "Reviewer"}
        if url.endswith("/me/accounts"):
            return {"data": [{"id": "p1", "name": "Test Page", "access_token": "ptok",
                              "instagram_business_account": {"id": "ig1", "username": "testig"}}]}
        if method == "GET":
            return {"status_code": "FINISHED"}
        return {"id": "post-1"}

    monkeypatch.setattr(marketing, "_call", fake)
    monkeypatch.setattr(marketing, "_sleep", lambda s: None)
    r = meta_client.get("/login/facebook")
    assert r.status_code == 303 and "facebook.com" in r.headers["location"] and "pages_manage_posts" in r.headers["location"]
    state = r.headers["location"].split("state=")[1].split("&")[0]
    assert meta_client.get("/callback/facebook?code=x&state=wrong").status_code == 303
    r = meta_client.get("/login/facebook")
    state = r.headers["location"].split("state=")[1].split("&")[0]
    r = meta_client.get(f"/callback/facebook?code=abc&state={state}")
    assert r.status_code == 303
    page = meta_client.get("/").text
    assert "Test Page" in page and "@testig" in page
    token = csrf_from(page)
    meta_client.post("/card", data={"csrf_token": token, "title": "E-visa India", "text": "3 steps"})
    page = meta_client.get("/").text
    img = page.split('src="/media/meta/')[1].split('"')[0]
    assert meta_client.get(f"/media/meta/{img}").headers["content-type"] == "image/jpeg"
    r = meta_client.post("/publish", data={"csrf_token": token, "target": "ig:p1", "message": "Hello", "with_image": "1"})
    assert r.status_code == 303
    assert "Published" in meta_client.get("/").text
    ig = [c for c in calls if "/ig1/" in c[1]]
    assert ig[0][2]["image_url"].startswith(f"http://{META}/media/meta/") and ig[-1][1].endswith("/ig1/media_publish")
    with SessionLocal() as db:
        conn = db.scalar(select(MetaConnection).where(MetaConnection.external_id == "fbuser1"))
        assert conn.data["pages"][0]["token"] == "ptok"
    meta_client.post("/disconnect", data={"csrf_token": token})
    with SessionLocal() as db:
        assert db.scalar(select(MetaConnection).where(MetaConnection.external_id == "fbuser1")) is None


def test_deletion_callback_and_deauthorize(meta_client, keys):
    with SessionLocal() as db:
        db.add(MetaConnection(kind="facebook", external_id="u-del", name="X", data={"user_token": "t"}))
        db.add(MetaConnection(kind="threads", external_id="u-deauth", name="Y", data={"token": "t"}))
        db.commit()
    assert meta_client.post("/data-deletion", data={"signed_request": _signed({"algorithm": "HMAC-SHA256", "user_id": "u-del"}, "wrong")}).status_code == 400
    r = meta_client.post("/data-deletion", data={"signed_request": _signed({"algorithm": "HMAC-SHA256", "user_id": "u-del"}, "sec1")})
    body = r.json()
    assert r.status_code == 200 and body["confirmation_code"] and body["url"].endswith(body["confirmation_code"])
    assert "completed" in meta_client.get(f"/data-deletion?code={body['confirmation_code']}").text
    r = meta_client.post("/deauthorize", data={"signed_request": _signed({"algorithm": "HMAC-SHA256", "user_id": "u-deauth"}, "sec2")})
    assert r.status_code == 200
    with SessionLocal() as db:
        assert not db.scalars(select(MetaConnection).where(MetaConnection.external_id.in_(["u-del", "u-deauth"]))).all()


def test_publish_requires_csrf(meta_client):
    assert meta_client.post("/publish", data={"target": "threads", "message": "x"}).status_code == 403


def test_import_login_into_marketing(make_session):
    from app import integrations
    from app.models import AppSetting

    from .test_admin import _admin
    with SessionLocal() as db:
        for row in db.scalars(select(MetaConnection)):
            db.delete(row)
        db.commit()
    admin = _admin(make_session)
    admin.post_form("/admin/integrations/meta/import", {}, token_from="/admin/integrations")
    assert "Нет входа" in admin.c.get("/admin/integrations").text
    with SessionLocal() as db:
        db.add(MetaConnection(kind="facebook", external_id="u1", name="Lev", data={"pages": [
            {"id": "p0", "name": "Other", "token": "TOK-OTHER", "ig_id": "", "ig_username": ""},
            {"id": "p1", "name": "Solo Florentin", "token": "PAGE-TOKEN-XYZ", "ig_id": "ig1", "ig_username": "solo.florentin"}]}))
        db.add(MetaConnection(kind="threads", external_id="t1", name="solo.florentin",
                              data={"token": "THREADS-TOKEN-XYZ", "expires": "2027-02-20T10:00:00+00:00"}))
        db.commit()
    r = admin.post_form("/admin/integrations/meta/import", {}, token_from="/admin/integrations")
    assert r.status_code == 303
    page = admin.c.get("/admin/integrations").text
    assert "Перенесено: страница Solo Florentin, Instagram @solo.florentin, Threads @solo.florentin" in page
    assert "PAGE-TOKEN-XYZ" not in page and "THREADS-TOKEN-XYZ" not in page
    assert (config.META_PAGE_ID, config.META_PAGE_TOKEN, config.META_IG_USER_ID) == ("p1", "PAGE-TOKEN-XYZ", "ig1")
    assert (config.THREADS_USER_ID, config.THREADS_TOKEN) == ("t1", "THREADS-TOKEN-XYZ")
    assert config.MARKETING_LIVE is False  # рабочий режим не включается сам
    with SessionLocal() as db:
        for key in ("META_PAGE_ID", "META_PAGE_TOKEN", "META_IG_USER_ID", "THREADS_USER_ID", "THREADS_TOKEN",
                    "THREADS_TOKEN_EXPIRES"):
            row = db.get(AppSetting, key)
            if row is not None:
                db.delete(row)
        for row in db.scalars(select(MetaConnection)):
            db.delete(row)
        db.commit()
        integrations.refresh(db)
