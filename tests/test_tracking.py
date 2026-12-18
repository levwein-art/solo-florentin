"""Путь паспорта по путешественникам (как в Reiseauftrag): отметки сотрудника, весь заказ сразу, что видит клиент."""
from sqlalchemy import select

from app.db import SessionLocal
from app.models import AuditLog, Case, Message, User

from .test_admin import _admin, _tag


def _order_of_two(make_session):
    c = make_session()
    email = f"family-{_tag()}@example.com"
    assert c.register(email).status_code == 303
    r = c.post_form("/order/ru-consular-visa", {"travelers": "2"}, token_from="/order/ru-consular-visa")
    assert r.status_code == 303
    with SessionLocal() as db:
        uid = db.scalar(select(User.id).where(User.email == email))
        ids = list(db.scalars(select(Case.id).where(Case.user_id == uid).order_by(Case.created_at, Case.id)))
    assert len(ids) == 2
    return c, ids


def test_staff_marks_whole_order_and_client_sees_it(make_session):
    admin = _admin(make_session)
    client, (a, b) = _order_of_two(make_session)
    page = admin.c.get(f"/admin/cases/{a}")
    assert "Паспорт и консульство" in page.text and "весь заказ (2 чел.)" in page.text
    r = admin.post_form(f"/admin/cases/{a}/track", {"milestone": "passport_in", "on": "2026-12-18", "whole_order": "1"},
                        token_from=f"/admin/cases/{a}")
    assert r.status_code == 303
    with SessionLocal() as db:
        for cid in (a, b):
            assert db.get(Case, cid).tracking == {"passport_in": "2026-12-18"}
            assert db.scalar(select(Message).where(Message.case_id == cid, Message.role == "system")
                             .order_by(Message.id.desc())).content.startswith("✓")
        assert db.scalar(select(AuditLog).where(AuditLog.case_id == b, AuditLog.action == "staff_track_set"))
    # только один путешественник: результат по второму
    r = admin.post_form(f"/admin/cases/{b}/track", {"milestone": "result_in", "result": "issued", "on": "2027-01-10"},
                        token_from=f"/admin/cases/{b}")
    with SessionLocal() as db:
        assert db.get(Case, b).tracking["result"] == "issued"
        assert "result_in" not in db.get(Case, a).tracking
    page = client.c.get(f"/cases/{b}")
    assert 'id="track"' in page.text and "18.12.2026" in page.text


def test_bad_input_and_clear(make_session):
    admin = _admin(make_session)
    _, (a, _b) = _order_of_two(make_session)
    for data in ({"milestone": "nope"}, {"milestone": "result_in"}, {"milestone": "passport_in", "on": "18.12.2026"}):
        admin.post_form(f"/admin/cases/{a}/track", data, token_from=f"/admin/cases/{a}")
    with SessionLocal() as db:
        assert db.get(Case, a).tracking is None
    admin.post_form(f"/admin/cases/{a}/track", {"milestone": "at_consulate"}, token_from=f"/admin/cases/{a}")
    admin.post_form(f"/admin/cases/{a}/track", {"milestone": "at_consulate", "action": "clear"}, token_from=f"/admin/cases/{a}")
    with SessionLocal() as db:
        assert db.get(Case, a).tracking is None


def test_client_cannot_mark(make_session):
    client, (a, _b) = _order_of_two(make_session)
    r = client.post_form(f"/admin/cases/{a}/track", {"milestone": "passport_in"}, token_from=f"/cases/{a}")
    assert r.status_code == 404
    with SessionLocal() as db:
        assert db.get(Case, a).tracking is None
