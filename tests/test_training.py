"""«Обучение»: запись psr.exe → шаги без личных данных, зашифрованный оригинал, срок хранения, путь клиента."""
import io
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

from app import config, training
from app.db import SessionLocal
from app.models import Case, TrainingRecording, User

from .test_admin import _admin

XML = """<UserActionData><RecordSession OSVersion="6.1" Count="3" StartTime="2026-12-23T10:15:00" StopTime="2026-12-23T10:20:00">
<EachAction ActionNumber="1" Time="10:15:02" FileName="MSACCESS.EXE" FileDescription="Microsoft Access">
<Description>Benutzer hat mit der linken Maustaste auf "Kunde (Bearbeiten)" in "Auftrag 4711 - Müller" geklickt</Description>
<Action>Linksklick</Action><UIAStack><Level Name="Reiseauftrag" ControlType="Fenster"/><Level Name="Kunde" ControlType="Bearbeiten"/></UIAStack>
<ScreenshotFileName>screenshot0001.JPEG</ScreenshotFileName></EachAction>
<EachAction ActionNumber="2" Time="10:15:09" FileName="MSACCESS.EXE" FileDescription="Microsoft Access">
<Description>Benutzereingabe über Tastatur in "Passnummer (Bearbeiten)" [C01X00T47 anna@example.com 0170 1234567 01.02.1980]</Description>
<Action>Tastatureingabe</Action><UIAStack><Level Name="Auftrag 4711 - Schmidt - Reiseauftrag" ControlType="Fenster"/><Level Name="Passnummer" ControlType="Bearbeiten"/></UIAStack></EachAction>
<EachAction ActionNumber="3" Time="10:16:00" FileName="chrome.exe" FileDescription="Google Chrome">
<Description>Benutzer hat auf "Weiter (Schaltfläche)" geklickt</Description><Action>Linksklick</Action>
<UIAStack><Level Name="visa.kdmid.ru" ControlType="Dokument"/><Level Name="Weiter" ControlType="Schaltfläche"/></UIAStack></EachAction>
</RecordSession></UserActionData>"""


def _mht(html):
    return ("MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary=\"=_X\"\r\n\r\n--=_X\r\n"
            "Content-Type: text/html; charset=\"utf-8\"\r\nContent-Transfer-Encoding: 8bit\r\n\r\n"
            f"<html><body>{html}</body></html>\r\n--=_X--\r\n").encode()


def _zip(html=XML):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Aufnahme_20261223_1015.mht", _mht(html))
    return buf.getvalue()


def test_parse_and_redact():
    steps, started = training.parse(_zip())
    assert [s["n"] for s in steps] == [1, 2, 3] and started.year == 2026
    assert steps[0]["program"] == "Microsoft Access" and "Reiseauftrag (Fenster) → Kunde (Bearbeiten)" == steps[0]["path"]
    blob = repr(steps)
    for secret in ("C01X00T47", "anna@example.com", "1234567", "1980", "4711"):
        assert secret not in blob
    assert steps[1]["description"].endswith('"Passnummer (Bearbeiten)" [ввод]')
    assert steps[1]["path"] == "Reiseauftrag (Fenster) → Passnummer (Bearbeiten)"
    assert started.hour == 10 and started.utcoffset().total_seconds() == 3600
    text = training.steps_text(steps)
    assert "Müller" not in text and "Schmidt" not in text and "Google Chrome | Linksklick | visa.kdmid.ru (Dokument) → Weiter (Schaltfläche)" in text


def test_text_fallback_without_xml():
    html = "<p>Schritt 1: (\u200e23.12.2026 10:15:02) Benutzer hat auf \"Speichern (Schaltfläche)\" geklickt</p>"
    steps, _ = training.parse(_zip(html))
    assert len(steps) == 1 and "Speichern" in steps[0]["description"] and "2026" not in steps[0]["time"]


def test_bad_files():
    for data, code in ((b"", "empty"), (b"PK\x03\x04broken", "bad_file"), (_zip("<p>nothing</p>"), "no_steps")):
        try:
            training.save(SessionLocal(), data, "x", "", None, "u")
        except training.RecordingError as e:
            assert e.code == code
        else:
            raise AssertionError(code)


def test_upload_page_journey_and_retention(make_session, monkeypatch):
    monkeypatch.setattr(training.llm, "configured", lambda: True)
    monkeypatch.setattr(training.llm, "complete", lambda system, msgs, **kw: "## Что делали\nВвод заказа" if "Müller" not in msgs[0]["content"] else None)
    with SessionLocal() as db:
        u = User(email=f"t-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", role="client")
        db.add(u)
        db.flush()
        case = Case(user_id=u.id, service_key="ru-evisa", status="review", answers={})
        db.add(case)
        db.commit()
        uid, cid = u.id, case.id
    admin = _admin(make_session)
    r = admin.post_form("/admin/training", {"title": "Виза РФ", "case_ref": cid},
                        files={"file": ("Aufnahme.zip", _zip(), "application/zip")}, token_from="/admin/training")
    assert r.status_code == 303 and r.headers["location"].startswith("/admin/training/")
    rec_url = r.headers["location"]
    page = admin.c.get(rec_url).text
    assert "Microsoft Access" in page and "C01X00T47" not in page and "Шаги" in page
    with SessionLocal() as db:
        rec = db.query(TrainingRecording).filter_by(case_id=cid).one()
        assert rec.service_key == "ru-evisa" and rec.stored_name
        raw = (config.DATA_DIR / "training" / rec.stored_name).read_bytes()
        assert b"C01X00T47" not in raw and training.read_original(rec) == _zip()
        rec_id = rec.id
    admin.post_form(f"{rec_url}/analyze", {}, token_from=rec_url)
    assert "Ввод заказа" in admin.c.get(rec_url).text
    admin.post_form("/admin/training/playbook/ru-evisa", {}, token_from="/admin/training")
    assert "Собрано из" in admin.c.get("/admin/training").text
    assert "Сотрудник оформлял: Виза РФ" in admin.c.get(f"/admin/clients/{uid}").text
    assert admin.c.get(f"/admin/training/{rec_id}/original").content == _zip()
    with SessionLocal() as db:
        assert training.purge_originals(db, now=datetime.now(timezone.utc) + timedelta(days=config.TRAINING_KEEP_DAYS + 1)) >= 1
        rec = db.get(TrainingRecording, rec_id)
        assert rec.stored_name is None and rec.steps
    assert admin.c.get(f"/admin/training/{rec_id}/original").status_code == 404


def test_training_is_staff_only(make_session):
    assert make_session().c.get("/admin/training", follow_redirects=False).status_code in (303, 401, 403, 404)
