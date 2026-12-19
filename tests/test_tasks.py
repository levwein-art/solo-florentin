"""Задачи для человека: расширение сообщает о капче или готовой анкете, сотрудники видят и получают уведомление."""
from sqlalchemy import select

from app import config, tasks
from app.db import SessionLocal
from app.models import StaffTask

from .test_admin import _admin
from .test_extension import _case, _token


def test_extension_creates_task_and_staff_closes_it(make_session, monkeypatch):
    sent = []
    monkeypatch.setattr(tasks, "notify_staff", lambda t: sent.append((t.kind, t.case_id)) or 1)
    _client, cid = _case(make_session)
    admin = _admin(make_session)
    h = {"Authorization": f"Bearer {_token(admin)}"}
    api = make_session().c
    r = api.post(f"/api/ext/cases/{cid}/tasks", headers=h,
                 json={"kind": "captcha", "url": "https://visa.kdmid.ru/LoginPage.aspx"})
    assert r.status_code == 200 and r.json()["new"]
    # повтор по тому же делу не плодит задачи и не шлёт уведомление второй раз
    r2 = api.post(f"/api/ext/cases/{cid}/tasks", headers=h, json={"kind": "captcha", "url": "javascript:alert(1)"})
    assert r2.json() == {"id": r.json()["id"], "new": False}
    assert sent == [("captcha", cid)]
    with SessionLocal() as db:
        t = db.get(StaffTask, r.json()["id"])
        assert t.url == "https://visa.kdmid.ru/LoginPage.aspx"  # небезопасная ссылка не перезаписала
    page = admin.c.get("/admin").text
    assert "Требуется ваше действие (1)" in page and "Пройдите капчу" in page and "visa.kdmid.ru/LoginPage.aspx" in page
    admin.post_form(f"/admin/tasks/{r.json()['id']}/done", {}, token_from="/admin")
    assert "Требуется ваше действие" not in admin.c.get("/admin").text
    # после закрытия новая капча — новая задача
    assert api.post(f"/api/ext/cases/{cid}/tasks", headers=h, json={"kind": "captcha"}).json()["new"]


def test_bad_requests(make_session):
    _client, cid = _case(make_session)
    admin = _admin(make_session)
    h = {"Authorization": f"Bearer {_token(admin)}"}
    api = make_session().c
    assert api.post(f"/api/ext/cases/{cid}/tasks", json={"kind": "captcha"}).status_code == 401
    assert api.post(f"/api/ext/cases/{cid}/tasks", headers=h, json={"kind": "hack"}).status_code == 422
    assert api.post("/api/ext/cases/nope/tasks", headers=h, json={"kind": "ready"}).status_code == 404


def test_message_has_no_personal_data(make_session, monkeypatch):
    _client, cid = _case(make_session)
    with SessionLocal() as db:
        from app.models import Case
        case = db.get(Case, cid)
        t, _ = tasks.create(db, case, "ready", note="Россия, консульская")
        text = tasks.message(t)
        assert cid[:8] in text and "Отправить" in text and "/admin#tasks" in text
        assert case.user.email not in text
        for v in (case.answers or {}).values():
            if isinstance(v, str) and len(v) > 3:
                assert v not in text
        db.rollback()
    calls = []
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setattr(config, "STAFF_TELEGRAM_CHAT_IDS", ["1", "2"])
    monkeypatch.setattr(config, "STAFF_ALERT_WHATSAPP", [])
    monkeypatch.setattr(tasks.httpx, "post", lambda url, json, timeout: calls.append(json) or type("R", (), {"status_code": 200})())
    with SessionLocal() as db:
        from app.models import Case
        t, _ = tasks.create(db, db.get(Case, cid), "captcha")
        assert tasks.notify_staff(t) == 2 and calls[0]["chat_id"] == "1"
        db.rollback()
