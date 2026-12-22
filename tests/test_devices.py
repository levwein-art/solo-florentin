"""Офисные устройства: строка паспорта из сканера, наклейка, штрихкод. Паспорта — образцы ICAO и руководства, не люди."""
from datetime import date

import pytest
from sqlalchemy import select

from app import labels, passport_mrz
from app.db import SessionLocal
from app.models import AuditLog, Case

from .test_admin import _admin
from .test_submission import _case

L1 = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<"
L2 = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
RTE = f"\x01\x5f\x00OU\x020{L1}\r{L2}\r\r\x03"  # рамка RTE Native: SOH, длина, адрес, STX, флаг, строки
TODAY = date(2026, 12, 22)


def test_passport_from_reader_frame():
    want = {"surname": "ERIKSSON", "given_names": "ANNA MARIA", "passport_number": "L898902C3", "nationality": "UTO",
            "birth_date": "1974-08-12", "sex": "f", "expiry_date": "2012-04-15"}
    for raw in (RTE, f"{L1}\n{L2}", f"\x020\r{L1}\r{L2}\r\x03", f"{L1.lower()}\r\n{L2.lower()}\r\n"):
        assert passport_mrz.parse(raw, TODAY) == (want, [])


def test_id_card_and_century():
    card = "I<UTOD231458907<<<<<<<<<<<<<<<\r7408122F1204159UTO<<<<<<<<<<<6\rERIKSSON<<ANNA<MARIA<<<<<<<<<<"
    data, bad = passport_mrz.parse(card, TODAY)
    assert data["passport_number"] == "D23145890" and data["surname"] == "ERIKSSON" and not bad
    child = L2[:13] + "200101" + passport_mrz.check_digit("200101") + L2[20:]
    assert passport_mrz.parse(f"{L1}\r{child}", TODAY)[0]["birth_date"] == "2020-01-01"


def test_misread_fields_are_not_used():
    data, bad = passport_mrz.parse(f"{L1.replace('ANNA', 'AN_A')}\r{L2.replace('L898902C3', 'L898903C3')}", TODAY)
    assert bad == ["given_names", "passport_number"] and "passport_number" not in data and data["surname"] == "ERIKSSON"
    for junk in ("", "hello", L1, "X" * 44 + "\r" + "X" * 44):
        with pytest.raises(passport_mrz.MrzError):
            passport_mrz.parse(junk)


def test_same_ignores_umlauts_and_hyphens():
    assert passport_mrz.same("surname", "Müller-Weiß", "MUELLER WEISS")
    assert passport_mrz.same("nationality", "Deutsch", "Germany")
    assert not passport_mrz.same("surname", "MUSTER", "ERIKSSON")


def test_staff_fills_case_from_passport(make_session):
    client, cid = _case(make_session)  # в анкете уже есть MUSTER и 1990-05-01
    admin = _admin(make_session)
    page = f"/admin/cases/{cid}"
    assert f'data-passport="{page}/passport"' in admin.c.get(page).text
    rows = {r["key"]: r for r in admin.post_json(f"{page}/passport", {"raw": RTE}, token_from=page).json()["rows"]}
    assert rows["last_name_latin"]["state"] == "diff" and rows["passport_number"]["state"] == "new"
    with SessionLocal() as db:
        assert "passport_number" not in db.get(Case, cid).answers  # без подтверждения ничего не пишем
    r = admin.post_json(f"{page}/passport", {"raw": RTE, "apply": True, "replace": ["birth_date"]}, token_from=page)
    assert r.status_code == 200
    with SessionLocal() as db:
        a = db.get(Case, cid).answers
        assert a["passport_number"] == "L898902C3" and a["sex"] == "f" and a["birth_date"] == "1974-08-12"
        assert a["last_name_latin"] == "MUSTER"  # расхождение, которое сотрудник не отметил
        for log in db.scalars(select(AuditLog).where(AuditLog.case_id == cid)):
            assert "L898902C3" not in log.detail and "ERIKSSON" not in log.detail
    found = admin.post_json("/admin/passport", {"raw": RTE}, token_from="/admin").json()["cases"]
    assert cid[:8] in [c["id"] for c in found]
    assert admin.post_json(f"{page}/passport", {"raw": "мусор"}, token_from=page).status_code == 422
    assert client.post_json(f"{page}/passport", {"raw": RTE}).status_code == 404
    with SessionLocal() as db:
        db.get(Case, cid).status = "done"
        db.commit()
    assert admin.post_json(f"{page}/passport", {"raw": RTE, "apply": True}, token_from=page).status_code == 409


def test_label_and_barcode(make_session):
    client, cid = _case(make_session)
    admin = _admin(make_session)
    code = labels.code_for(cid)
    assert len(code) == 13 and labels.case_prefix(code) == cid[:8]
    assert labels.case_prefix(code[:-1] + str((int(code[-1]) + 1) % 10)) is None
    assert labels.bars(code)[1] == 15 * 58 - 4
    html = admin.c.get(f"/admin/cases/{cid}/label").text
    assert "MUSTER" in html and f'aria-label="{code}"' in html and "@page" in admin.c.get("/static/label.css").text
    assert admin.c.get(f"/admin/scan/{code}").headers["location"] == f"/admin/cases/{cid}"
    assert admin.c.get("/admin/scan/4006381333931").headers["location"] == "/admin"
    assert "Устройства" in admin.c.get("/admin/devices").text
    for path in (f"/admin/cases/{cid}/label", f"/admin/scan/{code}", "/admin/devices"):
        assert client.c.get(path).status_code == 404
