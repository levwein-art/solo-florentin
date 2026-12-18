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
