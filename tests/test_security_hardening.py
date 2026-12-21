"""Защита сессий и входа: «выйти везде», смена роли, простой сотрудника, срок ключа расширения, лимиты."""
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app import config, security
from app.db import SessionLocal
from app.models import AuditLog, ExtToken, User

from .conftest import PASSWORD
from .test_admin import STAFF_PASSWORD, _admin, _login, _operator, _tag
from .test_extension import _token


def test_logout_all_kills_other_devices(make_session):
    email = f"cl-{_tag()}@example.com"
    phone = make_session()
    phone.register(email)
    laptop = make_session()
    assert _login(laptop, email, PASSWORD).status_code == 303
    assert laptop.c.get("/cabinet").status_code == 200
    r = phone.post_form("/account/logout-all", token_from="/account")
    assert r.status_code == 303
    assert laptop.c.get("/cabinet").status_code == 303  # старая cookie больше не действует
    assert phone.c.get("/cabinet").status_code == 200  # текущее устройство осталось в системе


def test_role_change_requires_new_login(make_session):
    admin = _admin(make_session)
    op, op_id, email = _operator(make_session, admin)
    admin.post_form(f"/admin/staff/{op_id}", {"role": "admin", "active": "1"}, token_from="/admin/staff")
    assert op.c.get("/admin").status_code == 303
    fresh = make_session()
    assert _login(fresh, email, STAFF_PASSWORD).headers["location"] == "/admin"
    assert fresh.c.get("/admin/staff").status_code == 200  # новые права после входа


def test_staff_session_expires_when_idle(make_session, monkeypatch):
    admin = _admin(make_session)
    assert admin.c.get("/admin").status_code == 200
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + config.STAFF_IDLE_MINUTES * 60 + 120)
    assert admin.c.get("/admin").status_code == 303


def test_failed_login_is_audited_and_ip_limited(make_session):
    email = f"cl-{_tag()}@example.com"
    make_session().register(email)
    s = make_session()
    assert _login(s, email, "wrong-password-1").status_code == 401
    with SessionLocal() as db:
        uid = db.scalar(select(User.id).where(User.email == email))
        assert db.scalar(select(AuditLog).where(AuditLog.user_id == uid, AuditLog.action == "login_failed"))
    # много разных адресов с одного IP — упираемся в общий лимит IP
    codes = [_login(s, f"x{i}-{_tag()}@example.com", "nope-nope-nope").status_code for i in range(security.login_ip_limiter.limit + 2)]
    assert 429 in codes


def test_extension_token_expires(make_session):
    admin = _admin(make_session)
    tok = _token(admin)
    c = make_session().c
    h = {"Authorization": f"Bearer {tok}"}
    assert c.get("/api/ext/me", headers=h).status_code == 200
    old = datetime.now(timezone.utc) - timedelta(days=config.EXT_TOKEN_DAYS + 1)
    with SessionLocal() as db:
        db.execute(update(ExtToken).where(ExtToken.revoked.is_(False)).values(created_at=old))
        db.commit()
    assert c.get("/api/ext/me", headers=h).status_code == 401


def test_no_databases_or_client_files_in_repo():
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    try:
        files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.split("\n")
    except (OSError, subprocess.CalledProcessError):
        return
    bad = [f for f in files if f.lower().rsplit(".", 1)[-1] in ("db", "sqlite", "sqlite3", "mdb", "accdb", "whl", "pem", "key")
           or f.lower().endswith(".tar.gz") or f.lower().endswith(".pdf")]
    assert not bad, bad


def test_answers_are_encrypted_in_database(make_session):
    from sqlalchemy import text
    from app import manage
    from app.db import engine
    from app.models import Case
    from .test_submission import _case
    _, cid = _case(make_session)
    with SessionLocal() as db:
        assert db.get(Case, cid).answers["last_name_latin"] == "MUSTER"  # приложение видит обычные данные
    with engine.connect() as conn:
        raw = conn.execute(text("SELECT answers FROM cases WHERE id = :i"), {"i": cid}).scalar()
    assert "MUSTER" not in str(raw) and "_enc" in str(raw)
    # старая незашифрованная запись читается и шифруется командой
    with engine.begin() as conn:
        conn.execute(text("UPDATE cases SET answers = :a WHERE id = :i"), {"a": '{"last_name_latin": "PLAIN"}', "i": cid})
    with SessionLocal() as db:
        assert db.get(Case, cid).answers == {"last_name_latin": "PLAIN"}
    assert manage.encrypt_data() >= 1
    with engine.connect() as conn:
        raw = conn.execute(text("SELECT answers FROM cases WHERE id = :i"), {"i": cid}).scalar()
    assert "PLAIN" not in str(raw)


def test_key_rotation_reads_old_data(monkeypatch):
    from cryptography.fernet import Fernet
    from app import files
    old_key = Fernet.generate_key().decode()
    monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", old_key)
    token = files._fernet().encrypt(b"passport")
    monkeypatch.setattr(config, "FILE_ENCRYPTION_KEY", Fernet.generate_key().decode() + "," + old_key)
    assert files._fernet().decrypt(token) == b"passport"


def test_client_exports_all_own_data(make_session):
    import io, json, zipfile
    from .test_submission import _case
    client, cid = _case(make_session)
    assert client.post_form("/account/export", {"password": "wrong"}, token_from="/account").status_code == 400
    r = client.post_form("/account/export", {"password": PASSWORD}, token_from="/account")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    data = json.loads(z.read("data.json"))
    case = next(c for c in data["cases"] if c["id"] == cid)
    assert case["answers"]["last_name_latin"] == "MUSTER"
    assert any(n.startswith("files/") for n in z.namelist())


def test_account_delete_removes_linked_rows(make_session):
    from app import tasks
    from app.models import Case, StaffTask
    from .test_submission import _case
    client, cid = _case(make_session)
    with SessionLocal() as db:
        tasks.create(db, db.get(Case, cid), "captcha", url="https://example.org")
        db.commit()
    r = client.post_form("/account/delete", {"password": PASSWORD}, token_from="/account")
    assert r.status_code == 303
    with SessionLocal() as db:
        assert db.get(Case, cid) is None
        assert not db.scalars(select(StaffTask).where(StaffTask.case_id == cid)).all()


def test_legal_pages_show_company_and_draft_banner(make_session):
    c = make_session().c
    for path in ("/impressum", "/datenschutz", "/agb", "/widerruf"):
        page = c.get(path).text
        assert "SOLO FLORENTIN" in page and "ENTWURF" in page
    assert "HRB 36665" in c.get("/impressum").text


def test_templates_have_no_inline_styles():
    """CSP запрещает style="...": браузер их молча игнорирует (так было с полем цены в админке)."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "app" / "templates"
    offenders = [str(p.relative_to(root)) for p in root.rglob("*.html") if 'style="' in p.read_text(encoding="utf-8")]
    assert offenders == []
