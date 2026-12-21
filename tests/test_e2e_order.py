"""Сквозной тест одного заказа целиком, в тестовом режиме.

Анкета → документы → оплата (Stripe test, подписанный вебхук) → подача на проверку →
задачи сотрудникам и уведомления → путь паспорта → ваучер (ОБРАЗЕЦ) → экспорт данных → удаление аккаунта.
Внешние сервисы (Stripe, Telegram/WhatsApp) подменены, реальные данные клиентов не используются.
"""
import io
import json
import uuid
import zipfile
from datetime import date, timedelta

from pypdf import PdfReader
from sqlalchemy import select

from app import catalog, config, payments, tasks
from app.db import SessionLocal
from app.models import Case, RetainedRecord, StaffTask, User, Voucher, VoucherHotel

from .conftest import PASSWORD
from .test_admin import _admin
from .test_casechat import PNG
from .test_extension import _token
from .test_payments import SECRET, _signed

SERVICE = "ru-consular-visa"
VROOT = "/admin/vouchers"


def _value(field: dict) -> str:
    """Синтетический ответ на поле анкеты (никаких реальных данных)."""
    t = field["type"]
    if t == "select":
        values = [c["value"] for c in field["choices"]]
        for preferred in ("tourist", "single", "no", "DE"):
            if preferred in values:
                return preferred
        return values[0]
    if t == "date":
        key = field["key"]
        if "birth" in key:
            return "1985-04-12"
        if "expiry" in key:
            return (date.today() + timedelta(days=3650)).isoformat()
        if "departure" in key or "_to" in key:
            return (date.today() + timedelta(days=70)).isoformat()
        if "issue" in key:
            return "2020-01-15"
        return (date.today() + timedelta(days=60)).isoformat()
    if t == "number":
        return "1"
    if "latin" in field["key"]:
        return "TESTOV" if "last" in field["key"] else "TEST"
    return "Тест"


def _fill_questionnaire(client, cid: str, svc: dict) -> dict:
    """Заполнить все обязательные поля так, как это делает клиент в форме (с условными полями)."""
    answers: dict[str, str] = {}
    for _ in range(5):  # условные поля появляются после ответа на «родительские»
        for f in svc["fields"]:
            if f["key"] not in answers and catalog.active(f, answers):
                answers[f["key"]] = _value(f)
        r = client.post_form(f"/cases/{cid}/answers", answers, token_from=f"/cases/{cid}")
        assert r.status_code in (200, 303), r.text[:300]
        with SessionLocal() as db:
            case = db.get(Case, cid)
            missing = catalog.progress(svc, case.answers or {}, case.documents)["missing_fields"]
        if not missing:
            return answers
    raise AssertionError(f"анкета не заполняется: {missing}")


def test_whole_order_end_to_end(make_session, monkeypatch):
    # --- тестовый режим: Stripe test, ваучер не боевой, уведомления перехвачены ---
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_e2e")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", SECRET)
    monkeypatch.delenv("VC_VOUCHER_LIVE", raising=False)
    alerts = []
    monkeypatch.setattr(tasks, "notify_staff", lambda t: alerts.append((t.kind, t.case_id)) or 1)

    admin = _admin(make_session)
    client = make_session()
    email = f"e2e-{uuid.uuid4().hex[:8]}@example.com"
    assert client.register(email).status_code == 303

    # 1. Заказ и анкета
    r = client.post_form(f"/order/{SERVICE}", {"travelers": "1"}, token_from=f"/order/{SERVICE}")
    assert r.status_code == 303
    cid = r.headers["location"].rsplit("/", 1)[-1]
    svc = catalog.get_service(SERVICE)
    _fill_questionnaire(client, cid, svc)

    # 2. Документы: все обязательные
    for d in svc["documents"]:
        if d.get("required"):
            r = client.post_form(f"/cases/{cid}/documents", {"kind": d["kind"]},
                                 files={"file": (f"{d['kind']}.png", PNG, "image/png")}, token_from=f"/cases/{cid}")
            assert r.status_code == 303, d["kind"]
    with SessionLocal() as db:
        case = db.get(Case, cid)
        assert catalog.progress(svc, case.answers, case.documents)["complete"]
        uid = case.user_id
        assert case.price_eur is None  # обычная виза: цена «по запросу»
    # сотрудник назначает цену, клиент видит её в чате дела
    page = f"/admin/cases/{cid}"
    assert 'action="/admin/cases/%s/price"' % cid in admin.c.get(page).text
    assert client.post_form(f"/admin/cases/{cid}/price", {"price": "245"}, token_from=f"/cases/{cid}").status_code == 404
    admin.post_form(f"{page}/price", {"price": "-5"}, token_from=page)
    admin.post_form(f"{page}/price", {"price": "245", "whole_order": "1"}, token_from=page)
    with SessionLocal() as db:
        price = db.get(Case, cid).price_eur
    assert price == 245
    assert any("245 €" in m["text"] for m in client.c.get(f"/api/cases/{cid}/chat").json()["messages"])

    # 3. До оплаты подать нельзя
    client.post_form(f"/cases/{cid}/submit", token_from=f"/cases/{cid}")
    with SessionLocal() as db:
        assert db.get(Case, cid).status != "review"

    # 4. Оплата: Checkout в Stripe test, затем подписанный вебхук
    sent = {}
    monkeypatch.setattr(payments, "_post", lambda path, data: sent.update(data) or
                        {"url": "https://checkout.stripe.com/c/pay/cs_test_e2e"})
    r = client.post_form(f"/cases/{cid}/pay", token_from=f"/cases/{cid}")
    assert r.headers["location"].startswith("https://checkout.stripe.com/")
    assert sent["line_items[0][price_data][unit_amount]"] == price * 100
    assert sent["invoice_creation[enabled]"] == "true"
    event = {"type": "checkout.session.completed", "data": {"object": {
        "id": "cs_test_e2e", "payment_status": "paid", "currency": "eur", "amount_total": price * 100,
        "payment_intent": "pi_test_e2e", "invoice": "in_test_e2e",
        "metadata": {"user_id": uid, "cases": cid}}}}
    body, h = _signed(event)
    assert client.c.post("/webhooks/stripe", content=body, headers=h).status_code == 200
    with SessionLocal() as db:
        case = db.get(Case, cid)
        assert case.paid_at is not None and case.payment_ref == "cs_test_e2e"

    # 5. Клиент отправляет на проверку
    client.post_form(f"/cases/{cid}/submit", token_from=f"/cases/{cid}")
    with SessionLocal() as db:
        assert db.get(Case, cid).status == "review"

    # 6. Сотрудник: расширение сообщает о капче и о готовой анкете, приходят уведомления
    ext = make_session().c
    hdr = {"Authorization": f"Bearer {_token(admin)}"}
    data = ext.get(f"/api/ext/cases/{cid}", headers=hdr).json()
    assert data["values"]["last_name_latin"] == "TESTOV"
    for kind in ("captcha", "ready"):
        r = ext.post(f"/api/ext/cases/{cid}/tasks", headers=hdr,
                     json={"kind": kind, "url": "https://visa.kdmid.ru/LoginPage.aspx"})
        assert r.status_code == 200, r.text
    assert sorted(alerts) == [("captcha", cid), ("ready", cid)]
    assert "Требуется ваше действие (2)" in admin.c.get("/admin").text
    with SessionLocal() as db:
        open_ids = list(db.scalars(select(StaffTask.id).where(StaffTask.case_id == cid)))
    for tid in open_ids:
        admin.post_form(f"/admin/tasks/{tid}/done", {}, token_from="/admin")
    assert "Требуется ваше действие" not in admin.c.get("/admin").text

    # 7. Подача и путь паспорта; клиент видит отметки
    admin.post_form(f"{page}/submission", {"app_ref": "TEST-E2E-1", "fee_paid": "1", "notify": "1"}, token_from=page)
    today = date.today().isoformat()
    for m in ("passport_in", "at_consulate"):
        assert admin.post_form(f"{page}/track", {"milestone": m, "on": today}, token_from=page).status_code == 303
    admin.post_form(f"{page}/track", {"milestone": "result_in", "result": "issued", "on": today}, token_from=page)
    with SessionLocal() as db:
        tr = db.get(Case, cid).tracking
        assert tr["passport_in"] == today and tr["result"] == "issued"
    cp = client.c.get(f"/cases/{cid}").text
    assert 'id="track"' in cp and "TEST-E2E-1" in cp

    # 8. Ваучер в тестовом режиме: номер «ОБРАЗЕЦ», клиенту не выдаётся
    with SessionLocal() as db:
        hotel = VoucherHotel(city="Москва", name="E2E Test Hotel", address="Тестовый адрес 1")
        db.add(hotel)
        db.commit()
        hid = hotel.id
    assert admin.post_form(VROOT + "/draft", {"cid": cid, "participants": [cid], "hotel_id": hid,
                                              "evidence": "E2E"}, token_from=VROOT).status_code == 303
    with SessionLocal() as db:
        vid = db.scalar(select(Voucher.id).where(Voucher.hotel_id == hid))
    assert admin.post_form(f"{VROOT}/{vid}/issue", {"confirmed": "true"}, token_from=VROOT).status_code == 303
    pdf = admin.c.get(f"{VROOT}/{vid}/pdf").content
    assert pdf.startswith(b"%PDF")
    text = "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "ОБРАЗЕЦ" in text
    with SessionLocal() as db:
        v = db.get(Voucher, vid)
        assert not (v.number or "").startswith("VC-")  # боевой номер не тратится в тестовом режиме
    assert client.c.get(f"/cases/{cid}/voucher?pdf=true").status_code == 404

    # 9. DSGVO: выгрузка своих данных
    r = client.post_form("/account/export", {"password": PASSWORD}, token_from="/account")
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert any("TESTOV" in z.read(n).decode("utf-8", "ignore") for n in z.namelist() if n.endswith(".json"))

    # 10. Удаление аккаунта: всё стёрто, в Stripe остаётся только обезличенная ссылка на платёж
    monkeypatch.setattr(payments, "_get", lambda path: {"id": "cs_test_e2e", "payment_intent": "pi_test_e2e",
                                                         "invoice": "in_test_e2e"})
    monkeypatch.setattr(payments, "_post", lambda path, data: {})
    assert client.post_form("/account/delete", {"password": PASSWORD}, token_from="/account").status_code == 303
    with SessionLocal() as db:
        assert db.get(Case, cid) is None
        assert db.scalar(select(User).where(User.email == email)) is None
        rec = db.scalar(select(RetainedRecord).where(RetainedRecord.reference == "cs_test_e2e"))
        assert rec is not None
        blob = json.dumps(rec.data, ensure_ascii=False)
        assert "TESTOV" not in blob and "@" not in blob
    # старая сессия больше не работает
    assert client.c.get(f"/cases/{cid}").status_code in (303, 401, 404)


def test_group_order_shows_each_traveller(make_session):
    """Групповой заказ: на странице дела видно всех путешественников и можно перейти к каждому."""
    s = make_session()
    s.register(f"group-{uuid.uuid4().hex[:8]}@example.com")
    r = s.post_form("/order/ru-evisa", {"option": "standard", "travelers": "3"}, token_from="/order/ru-evisa")
    assert r.status_code == 303
    first = r.headers["location"]
    with SessionLocal() as db:
        case = db.get(Case, first.rsplit("/", 1)[1])
        ids = [c.id for c in db.scalars(select(Case).where(Case.order_ref == case.order_ref).order_by(Case.created_at, Case.id))]
    assert len(ids) == 3
    page = s.c.get(first).text
    for i, cid in enumerate(ids, 1):
        assert f'href="/cases/{cid}"' in page
        assert f"Путешественник {i}" in page
    cab = s.c.get("/cabinet").text
    assert cab.index("Путешественник 1/3") < cab.index("Путешественник 2/3") < cab.index("Путешественник 3/3")
