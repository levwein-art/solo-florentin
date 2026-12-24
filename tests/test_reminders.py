"""Отслеживание заказа (этапы, «что дальше») и автоматические напоминания клиентам и сотрудникам."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import catalog, config, mailer, reminders
from app.db import SessionLocal
from app.models import AppSetting, AuditLog, Case, Message, User

from .test_admin import _admin, _operator, _tag

# среда, 11:00 по Берлину — рабочее время
NOW = datetime(2027, 3, 10, 10, 0, tzinfo=timezone.utc)
TODAY = date(2027, 3, 10)


def _client(db, lang="ru", email_reminders=True) -> User:
    u = User(email=f"rem-{_tag()}@example.com", password_hash="x", full_name="Anna Test", lang=lang,
             email_reminders=email_reminders)
    db.add(u)
    db.flush()
    return u


def _case(db, user, service="ru-evisa", status="collecting", answers=None, idle_days=5, **kw) -> Case:
    c = Case(user_id=user.id, service_key=service, status=status, answers=answers or {}, **kw)
    db.add(c)
    db.flush()
    stamp = NOW - timedelta(days=idle_days)
    db.execute(Case.__table__.update().where(Case.__table__.c.id == c.id).values(updated_at=stamp, created_at=stamp))
    db.commit()
    db.refresh(c)
    return c


def _notices(db, case_id):
    return [m.content for m in db.scalars(select(Message).where(Message.case_id == case_id, Message.role == "system")
                                          .order_by(Message.id))]


@pytest.fixture(autouse=True)
def _clean():
    """Другие тесты оставляют дела в базе: напоминания проверяем только на своих."""
    with SessionLocal() as db:
        for c in db.scalars(select(Case)):
            c.reminders = {"off": True}
        db.commit()
    mailer.SENT_TEST.clear()
    yield


def _keys(case, today=TODAY):
    return [d.key.split(":")[0] for d in reminders.due(case, today)]


# ---------- что видит клиент ----------

def test_stages_and_next_step():
    with SessionLocal() as db:
        u = _client(db)
        c = _case(db, u, status="draft")
        st = reminders.stages(c, "ru")
        assert [s["state"] for s in st][:2] == ["current", "todo"]
        assert reminders.next_step(c, "ru").startswith("Заполните анкету")
        first = next(f["key"] for f in catalog.get_service("ru-evisa")["fields"] if f.get("required"))
        c.answers = {first: "Test"}
        assert "Осталось добавить" in reminders.next_step(c, "ru")

        c.status = "submitted"
        c.submission = {"decision_on": (date.today() + timedelta(days=5)).isoformat()}
        st = reminders.stages(c, "ru")
        assert [s["key"] for s in st if s["state"] == "done"] == ["fill", "review"]
        assert [s["key"] for s in st if s["state"] == "current"] == ["submitted"]
        assert "ждём решения" in reminders.next_step(c, "ru") and "примерно к" in reminders.next_step(c, "ru")

        c.tracking = {"result_in": date.today().isoformat(), "result": "issued"}
        assert "заберите" in reminders.next_step(c, "ru")
        c.status = "done"
        assert all(s["state"] == "done" for s in reminders.stages(c, "ru") if s["key"] != "pay")
        c.status = "cancelled"
        assert reminders.stages(c, "ru") == [] and reminders.next_step(c, "ru") == ""


def test_document_service_has_work_stage():
    with SessionLocal() as db:
        c = _case(db, _client(db), service="business-plan", status="submitted")
        assert "work" in [s["key"] for s in reminders.stages(c, "de")]


# ---------- какие напоминания положены ----------

def test_missing_documents_after_two_quiet_days():
    with SessionLocal() as db:
        u = _client(db)
        fresh = _case(db, u, idle_days=1)
        quiet = _case(db, u, idle_days=2)
        assert "missing" not in _keys(fresh)
        d = next(d for d in reminders.due(quiet, TODAY) if d.key == "missing")
        assert "не хватает" in d.text and "Скан" in d.text or "фото" in d.text.lower()


def test_apply_deadline_and_urgent():
    with SessionLocal() as db:
        u = _client(db)
        lead = reminders.lead_days({"key": "ru-evisa", "country": "russia", "kind": "evisa"})
        soon = _case(db, u, answers={"arrival_date": (TODAY + timedelta(days=lead + 5)).isoformat()})
        burning = _case(db, u, answers={"arrival_date": (TODAY + timedelta(days=lead)).isoformat()})
        far = _case(db, u, answers={"arrival_date": (TODAY + timedelta(days=lead + 30)).isoformat()})
        assert "apply_by" in _keys(soon) and "apply_urgent" not in _keys(soon)
        assert "apply_urgent" in _keys(burning)
        assert not {"apply_by", "apply_urgent"} & set(_keys(far))
        urgent = reminders.urgent_trips(db, TODAY)
        ids = [r["case"].id for r in urgent]
        assert soon.id in ids and burning.id in ids and far.id not in ids
        assert next(r for r in urgent if r["case"].id == burning.id)["late"]


def test_passport_validity():
    with SessionLocal() as db:
        u = _client(db)
        dep = TODAY + timedelta(days=60)
        short = _case(db, u, answers={"departure_date": dep.isoformat(),
                                      "passport_expiry_date": (dep + timedelta(days=90)).isoformat()})
        ok = _case(db, u, answers={"departure_date": dep.isoformat(),
                                   "passport_expiry_date": (dep + timedelta(days=400)).isoformat()})
        expired = _case(db, u, answers={"passport_expiry_date": (TODAY - timedelta(days=1)).isoformat()})
        assert "passport" in _keys(short) and "passport" not in _keys(ok)
        assert "просрочен" in next(d.text for d in reminders.due(expired, TODAY) if d.key == "passport")


def test_appointment_pickup_trip_and_passport_soon():
    with SessionLocal() as db:
        u = _client(db)
        appt = _case(db, u, status="submitted",
                     submission={"appt_at": f"{(TODAY + timedelta(days=1)).isoformat()}T10:30", "appt_place": "Konsulat"})
        d = next(d for d in reminders.due(appt, TODAY) if d.key.startswith("appointment:"))
        assert "10:30" in d.text and "Konsulat" in d.text
        back = _case(db, u, status="submitted", tracking={"result_in": (TODAY - timedelta(days=2)).isoformat(), "result": "issued"})
        assert "pickup" in _keys(back)
        handed = _case(db, u, status="done", tracking={"result_in": "2027-03-01", "handed_out": "2027-03-02", "result": "issued"},
                       answers={"arrival_date": (TODAY + timedelta(days=2)).isoformat(),
                                "passport_expiry_date": (TODAY + timedelta(days=100)).isoformat()})
        keys = _keys(handed)
        assert "pickup" not in keys and "trip" in keys and "passport_soon" in keys
        soon = next(d for d in reminders.due(handed, TODAY) if d.key.startswith("passport_soon"))
        assert soon.email is False  # не реклама по почте


# ---------- рассылка ----------

def test_run_posts_once_repeats_and_respects_limits():
    with SessionLocal() as db:
        u = _client(db)
        c = _case(db, u)
        before = c.updated_at
        assert reminders.run(db, now=NOW).posted >= 1
        notes = _notices(db, c.id)
        assert any(n.startswith("🔔") and "не хватает" in n for n in notes)
        db.refresh(c)
        assert c.reminders["sent"]["missing"] == {"on": "2027-03-10", "n": 1}
        assert c.updated_at == before  # напоминание не «оживляет» дело
        # тот же день — не повторяется
        reminders.run(db, now=NOW)
        assert len(_notices(db, c.id)) == len(notes)
        # через 3 дня — повтор, всего не больше 3 раз
        for days in (3, 6, 9, 12):
            reminders.run(db, now=NOW + timedelta(days=days))
        db.refresh(c)
        assert c.reminders["sent"]["missing"]["n"] == 3
        assert sum("не хватает" in n for n in _notices(db, c.id)) == 3


def test_run_outside_office_hours_and_switched_off():
    with SessionLocal() as db:
        u = _client(db)
        c = _case(db, u)
        night = datetime(2027, 3, 10, 22, 0, tzinfo=timezone.utc)
        sunday = datetime(2027, 3, 14, 10, 0, tzinfo=timezone.utc)
        assert reminders.run(db, now=night).posted == 0 and reminders.run(db, now=sunday).posted == 0
        reminders.set_enabled(c, False)
        db.commit()
        reminders.run(db, now=NOW)
        assert _notices(db, c.id) == []


def test_email_test_mode_one_letter_per_client(monkeypatch):
    monkeypatch.setattr(config, "MAIL_LIVE", False)
    with SessionLocal() as db:
        u = _client(db, lang="de")
        _case(db, u)
        _case(db, u)
        quiet = _client(db, email_reminders=False)
        _case(db, quiet)
        reminders.run(db, now=NOW)
    mine = [m for m in mailer.SENT_TEST if m["to"] == u.email]
    assert len(mine) == 1 and mine[0]["subject"].startswith("Solo Florentin: Erinnerung")
    assert mine[0]["body"].count("/cases/") == 2
    assert not [m for m in mailer.SENT_TEST if m["to"] == quiet.email]


def test_staff_digest_once_a_day_without_personal_data(monkeypatch):
    sent = []
    monkeypatch.setattr(reminders.tasks, "send_staff_text", lambda text: sent.append(text) or 1)
    with SessionLocal() as db:
        db.query(AppSetting).filter(AppSetting.key == reminders.DIGEST_KEY).delete()
        db.commit()
        u = _client(db)
        lead = reminders.lead_days({"key": "ru-evisa", "country": "russia", "kind": "evisa"})
        _case(db, u, answers={"arrival_date": (TODAY + timedelta(days=lead)).isoformat()})
        early = datetime(2027, 3, 10, 6, 0, tzinfo=timezone.utc)  # 7:00 в Берлине
        assert reminders.send_staff_digest(db, now=early) is False and sent == []
        assert reminders.send_staff_digest(db, now=NOW) is True
        assert reminders.send_staff_digest(db, now=NOW + timedelta(hours=3)) is False
    assert len(sent) == 1 and "Поездка скоро" in sent[0]
    assert u.email not in sent[0] and "Anna" not in sent[0]


# ---------- страницы ----------

def test_client_pages_show_stages_and_account_toggle(make_session):
    s = make_session()
    email = f"track-{_tag()}@example.com"
    assert s.register(email).status_code == 303
    r = s.post_form("/order/ru-consular-visa", {"travelers": "1"}, token_from="/order/ru-consular-visa")
    case_url = r.headers["location"]
    page = s.c.get(case_url).text
    assert 'id="stages"' in page and 'id="next-step"' in page and "Что дальше" in page
    assert 'class="case-next"' in s.c.get("/cabinet").text
    assert 'id="reminders"' in s.c.get("/account").text
    s.post_form("/account/reminders", {}, token_from="/account")
    with SessionLocal() as db:
        assert db.scalar(select(User.email_reminders).where(User.email == email)) is False
    s.post_form("/account/reminders", {"email_reminders": "1"}, token_from="/account")
    with SessionLocal() as db:
        assert db.scalar(select(User.email_reminders).where(User.email == email)) is True


def test_staff_toggle_run_and_dashboard(make_session):
    admin = _admin(make_session)
    op, _, _ = _operator(make_session, admin)
    with SessionLocal() as db:
        u = _client(db)
        lead = reminders.lead_days({"key": "ru-evisa", "country": "russia", "kind": "evisa"})
        c = _case(db, u, answers={"arrival_date": (date.today() + timedelta(days=lead)).isoformat()})
        c.reminders = None
        db.commit()
        cid = c.id
    dash = admin.c.get("/admin").text
    assert 'id="urgent"' in dash and cid[:8] in dash and "горит" in dash
    page = admin.c.get(f"/admin/cases/{cid}").text
    assert 'id="reminders"' in page and "Уйдёт при ближайшей рассылке" in page
    # оператор не может запустить рассылку, суперадмин может
    assert op.post_form("/admin/reminders/run", {}, token_from="/admin").status_code in (403, 404)
    assert admin.post_form("/admin/reminders/run", {}, token_from="/admin").status_code == 303
    with SessionLocal() as db:
        assert any("Срочно" in n for n in _notices(db, cid))
        assert db.scalar(select(AuditLog).where(AuditLog.action == "staff_reminders_run"))
    admin.post_form(f"/admin/cases/{cid}/reminders", {}, token_from=f"/admin/cases/{cid}")
    with SessionLocal() as db:
        assert db.get(Case, cid).reminders.get("off") is True
    assert "выключены" in admin.c.get(f"/admin/cases/{cid}").text
    # клиент не может трогать чужие настройки дела
    other = make_session()
    other.register(f"x-{_tag()}@example.com")
    assert other.post_form(f"/admin/cases/{cid}/reminders", {"enabled": "1"}).status_code in (303, 403, 404)
    with SessionLocal() as db:
        assert db.get(Case, cid).reminders.get("off") is True
