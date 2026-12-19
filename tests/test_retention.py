"""Удаление клиента: всё стирается, остаётся только обезличенная ссылка на платёж в Stripe."""
import json
from datetime import datetime, timezone

from sqlalchemy import select

from app import config, payments, retention
from app.db import SessionLocal
from app.models import Case, RetainedRecord, Voucher, VoucherHotel

from .conftest import PASSWORD
from .test_admin import _admin
from .test_vouchers import ROOT, setup_order


def test_delete_keeps_only_anonymous_stripe_link(make_session, monkeypatch):
    from app.vouchers import active
    monkeypatch.setenv("VC_VOUCHER_LIVE", "1")
    monkeypatch.setenv("VC_VOUCHER_ISSUER", "SYNTHETIC TEST")
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    calls = []
    monkeypatch.setattr(payments, "_get", lambda path: {"id": "cs_test_ret", "payment_intent": "pi_1", "invoice": "in_1"})
    monkeypatch.setattr(payments, "_post", lambda path, data: calls.append((path, data)) or {})
    admin = _admin(make_session)
    client, cid = setup_order(make_session)
    with SessionLocal() as db:
        c = db.get(Case, cid)
        c.paid_at, c.payment_ref, c.price_eur = datetime(2026, 3, 1, tzinfo=timezone.utc), "cs_test_ret", 120
        h = VoucherHotel(city="Омск", name="Тест", address="Пример")
        db.add(h)
        db.commit()
        assert admin.post_form(ROOT + "/draft", {"cid": cid, "participants": [cid], "hotel_id": h.id,
                                                 "evidence": "TEST"}).status_code == 303
        vid = active(db, cid).id
    assert admin.post_form(ROOT + "/" + vid + "/issue", {"confirmed": "true"}).status_code == 303
    # номер ваучера ушёл в метаданные платежа и счёта Stripe
    assert {p for p, _ in calls} == {"/payment_intents/pi_1", "/invoices/in_1"}
    assert any(v.startswith("VC-") for _, d in calls for v in d.values())

    r = client.post_form("/account/delete", {"password": PASSWORD}, token_from="/account")
    assert r.status_code == 303
    with SessionLocal() as db:
        assert db.get(Case, cid) is None
        rec = db.scalar(select(RetainedRecord).where(RetainedRecord.reference == "cs_test_ret"))
        blob = json.dumps(rec.data, ensure_ascii=False)
        assert rec.data["stripe"] == "cs_test_ret" and rec.data["amount_eur"] == 120 and rec.data["vouchers"]
        assert "DEMO" not in blob and "TEST" not in blob and "@" not in blob  # ни имени, ни почты
        assert rec.delete_after.year == 2035  # конец 2026 + 8 лет
        v = db.get(Voucher, vid)
        assert v.number and v.encrypted_pdf is None  # номер остаётся для нумерации, PDF с именем — нет
    assert "Stripe" in client.c.get("/").text  # клиент видит, что осталось и где

    with SessionLocal() as db:
        assert retention.purge_expired(db, now=datetime(2035, 1, 2, tzinfo=timezone.utc)) >= 1
        assert db.scalar(select(RetainedRecord).where(RetainedRecord.reference == "cs_test_ret")) is None


def test_checkout_asks_stripe_for_invoice(make_session, monkeypatch):
    from .test_submission import _case
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    sent = {}
    monkeypatch.setattr(payments, "_post", lambda path, data: sent.update(data) or {"url": "https://checkout.stripe.com/x"})
    s, cid = _case(make_session)
    s.post_form(f"/cases/{cid}/pay", token_from=f"/cases/{cid}")
    assert sent["invoice_creation[enabled]"] == "true"
    assert sent["payment_intent_data[metadata][cases]"] == cid[:8]
