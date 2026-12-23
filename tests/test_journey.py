"""Путь клиента: звонок находит клиента по номеру из анкеты, лента в карточке клиента."""
import random
import uuid

from app import journey
from app.db import SessionLocal
from app.models import Case, Conversation, PhoneCall, User

from .test_admin import _admin
from .test_telephony import _ev, _on, _post


def _number():
    return "170" + "".join(random.choice("0123456789") for _ in range(7))


def _client(phone=None, wa=None):
    with SessionLocal() as db:
        u = User(email=f"j-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", full_name="Anna Test", role="client")
        db.add(u)
        db.flush()
        case = None
        if phone:
            case = Case(user_id=u.id, service_key="ru-evisa", status="review", answers={"phone": phone})
            db.add(case)
        if wa:
            db.add(Conversation(channel="whatsapp", wa_id=wa, user_id=u.id))
        db.commit()
        return u.id, (case.id if case else None)


def test_phone_key_same_for_all_formats():
    k = journey.phone_key("+49 170 1234567")
    assert k and k == journey.phone_key("0049 170 1234567") == journey.phone_key("0170/123 45 67")
    assert journey.phone_key("1234567") != k
    assert journey.phone_key("377") is None and journey.phone_key("") is None and journey.phone_key(None) is None
    assert "1234567" not in k


def test_call_links_to_client_and_shows_journey(make_session, monkeypatch):
    _on(monkeypatch, [])
    n = _number()
    uid, cid = _client(phone=f"0{n[:3]} {n[3:]}")
    c = make_session().c
    call_id = f"j-{uuid.uuid4().hex[:6]}"
    _post(c, _ev(call_id, "received", "alerting", number=f"+49{n}"))
    _post(c, _ev(call_id, "connected", "connected", number=f"+49{n}"))
    _post(c, _ev(call_id, "disconnected", "disconnected", number=f"+49{n}"))
    with SessionLocal() as db:
        call = db.query(PhoneCall).filter_by(external_id=call_id).one()
        assert call.user_id == uid and call.case_id == cid and not call.missed
    admin = _admin(make_session)
    page = admin.c.get(f"/admin/clients/{uid}").text
    assert "Путь клиента" in page and "Позвонил(а) в офис" in page and "Начат заказ" in page and "Регистрация" in page
    assert f"/admin/clients/{uid}" in admin.c.get("/admin/calls").text
    case_page = admin.c.get(f"/admin/cases/{cid}").text
    assert "Звонки клиента (1)" in case_page and f"/admin/clients/{uid}" in case_page


def test_call_before_form_is_linked_later(make_session, monkeypatch):
    _on(monkeypatch, [])
    n = _number()
    c = make_session().c
    call_id = f"j-{uuid.uuid4().hex[:6]}"
    _post(c, _ev(call_id, "received", "alerting", number=f"+49{n}"))
    _post(c, _ev(call_id, "disconnected", "disconnected", number=f"+49{n}"))
    with SessionLocal() as db:
        assert db.query(PhoneCall).filter_by(external_id=call_id).one().user_id is None
    uid, _ = _client(phone=f"+49 {n}")
    admin = _admin(make_session)
    page = admin.c.get(f"/admin/clients/{uid}").text
    assert "Пропущенный звонок" in page
    with SessionLocal() as db:
        call = db.query(PhoneCall).filter_by(external_id=call_id).one()
        assert call.user_id == uid
        call.callback_done_at = call.started_at  # не оставлять «перезвонить» другим тестам общей базы
        db.commit()


def test_whatsapp_number_links_without_case(make_session, monkeypatch):
    _on(monkeypatch, [])
    n = _number()
    uid, _ = _client(wa=f"49{n}")
    c = make_session().c
    call_id = f"j-{uuid.uuid4().hex[:6]}"
    _post(c, _ev(call_id, "received", "alerting", number=f"0{n}"))
    with SessionLocal() as db:
        call = db.query(PhoneCall).filter_by(external_id=call_id).one()
        assert call.user_id == uid and call.case_id is None


def test_journey_page_staff_only_and_clients_only(make_session):
    uid, _ = _client()
    assert make_session().c.get(f"/admin/clients/{uid}", follow_redirects=False).status_code in (303, 401, 403, 404)
    admin = _admin(make_session)
    assert admin.c.get("/admin/clients/nope").status_code == 404
    with SessionLocal() as db:
        staff_id = db.query(User).filter(User.role == "admin").first().id
    assert admin.c.get(f"/admin/clients/{staff_id}").status_code == 404
