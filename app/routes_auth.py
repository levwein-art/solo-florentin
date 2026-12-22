import re
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from . import files, gdpr, i18n, retention, security
from .db import get_db
from .models import Conversation, InsuranceClick, PhoneCall, StaffTask, User
from .web import audit, client_ip, csrf_guard, current_lang, flash, home_for, optional_user, render, require_user

router = APIRouter()


def safe_next(value: str | None) -> str | None:
    """Только локальный путь: защищает от открытого редиректа на чужой сайт."""
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value and len(value) < 300:
        return value
    return None
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


def _login_session(request: Request, user: User, db: Session | None = None) -> None:
    lang = current_lang(request)
    if not user.is_staff:
        if request.session.get("lang_pick") and db is not None and user.lang != lang:
            user.lang = lang  # язык выбрали на сайте до входа: письма и напоминания тоже на нём
            db.commit()
        elif not request.session.get("lang_pick") and user.lang in i18n.SUPPORTED:
            lang = user.lang  # иначе сайт открывается на языке клиента из аккаунта
    pick = request.session.get("lang_pick")
    chat_id = request.session.get("chat_id")  # переписку в виджете до входа переносим в аккаунт
    request.session.clear()  # защита от фиксации сессии
    request.session["uid"] = user.id
    request.session["sv"] = user.session_version or 0
    if user.is_staff:
        request.session["seen"] = int(time.time())
    request.session["lang"] = lang
    if pick:
        request.session["lang_pick"] = 1
    if chat_id:
        request.session["chat_id"] = chat_id


@router.get("/register")
def register_form(request: Request, next: str = "", user: User | None = Depends(optional_user)):
    if user:
        return RedirectResponse(safe_next(next) or home_for(user), status_code=303)
    return render(request, "register.html", user=None, next=safe_next(next) or "")


@router.post("/register", dependencies=[Depends(csrf_guard)])
def register(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    full_name: str = Form(""),
    consent: str = Form(""),
    next: str = Form(""),
    db: Session = Depends(get_db),
):
    if not security.register_limiter.allow(client_ip(request)):
        return render(request, "register.html", status_code=429, error="err_rate", next=safe_next(next) or "")
    email = email.strip().lower()
    if not consent:
        return render(request, "register.html", status_code=400, error="err_consent", email=email, full_name=full_name, next=safe_next(next) or "")
    if len(password) < 10 or len(password) > 200:
        return render(request, "register.html", status_code=400, error="err_password", email=email, full_name=full_name, next=safe_next(next) or "")
    if not EMAIL_RE.match(email) or len(email) > 254:
        return render(request, "register.html", status_code=400, error="err_register", email=email, full_name=full_name, next=safe_next(next) or "")
    exists = db.scalar(select(User).where(User.email == email))
    if exists:
        # тот же ответ, что и при других ошибках: не раскрываем, есть ли такая почта
        return render(request, "register.html", status_code=400, error="err_register", email=email, full_name=full_name, next=safe_next(next) or "")
    user = User(
        email=email,
        password_hash=security.hash_password(password),
        full_name=full_name.strip()[:200],
        lang=current_lang(request),
        consent_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()
    audit(db, "register", user_id=user.id)
    _login_session(request, user, db)
    return RedirectResponse(safe_next(next) or "/cabinet", status_code=303)


@router.get("/login")
def login_form(request: Request, next: str = "", user: User | None = Depends(optional_user)):
    if user:
        return RedirectResponse(safe_next(next) or home_for(user), status_code=303)
    return render(request, "login.html", user=None, next=safe_next(next) or "")


@router.post("/login", dependencies=[Depends(csrf_guard)])
def login(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    next: str = Form(""),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    ip = client_ip(request)
    if not security.login_ip_limiter.allow(ip) or not security.login_limiter.allow(f"{ip}|{email}"):
        return render(request, "login.html", status_code=429, error="err_rate", next=safe_next(next) or "")
    user = db.scalar(select(User).where(User.email == email))
    if not security.verify_password(password[:200], user.password_hash if user else None) or not user or not user.is_active:
        if user is not None:
            # видно в журнале: подбор пароля к конкретному аккаунту (сам адрес в журнал не пишем)
            audit(db, "login_failed", user_id=user.id)
        return render(request, "login.html", status_code=401, error="err_login", email=email, next=safe_next(next) or "")
    if needs_second_factor(user):
        # Точка подключения 2FA (см. docs/SECURITY.md): здесь будет шаг ввода кода, а не вход сразу
        raise NotImplementedError("2FA step is not implemented yet")
    audit(db, "login", user_id=user.id)
    _login_session(request, user, db)
    target = home_for(user) if user.is_staff else (safe_next(next) or "/cabinet")
    return RedirectResponse(target, status_code=303)


def needs_second_factor(user: User) -> bool:
    """Нужен ли второй фактор после верного пароля. Пока 2FA нет — всегда False.
    План: сначала обязательна для сотрудников (user.is_staff), затем по желанию для клиентов."""
    return False


@router.post("/account/logout-all", dependencies=[Depends(csrf_guard)])
def logout_all(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """Выйти на всех устройствах: старые cookie перестают действовать."""
    user.session_version = (user.session_version or 0) + 1
    db.commit()
    audit(db, "logout_all", user_id=user.id)
    _login_session(request, user)  # текущее устройство остаётся в системе с новой версией
    return RedirectResponse("/account", status_code=303)


@router.post("/logout", dependencies=[Depends(csrf_guard)])
def logout(request: Request):
    lang = current_lang(request)
    request.session.clear()
    request.session["lang"] = lang
    return RedirectResponse("/", status_code=303)


@router.get("/account")
def account(request: Request, user: User = Depends(require_user)):
    return render(request, "account.html", user=user)


@router.post("/account/reminders", dependencies=[Depends(csrf_guard)])
def account_reminders(request: Request, email_reminders: str = Form(""), user: User = Depends(require_user),
                      db: Session = Depends(get_db)):
    """Напоминания по почте вкл/выкл. В кабинете они приходят всегда."""
    user.email_reminders = bool(email_reminders)
    db.commit()
    audit(db, "email_reminders_" + ("on" if user.email_reminders else "off"), user_id=user.id)
    flash(request, "account_reminders_saved")
    return RedirectResponse("/account", status_code=303)


@router.post("/account/export", dependencies=[Depends(csrf_guard)])
def export_account(
    request: Request,
    password: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """DSGVO Art. 15 и 20: копия всех данных клиента (анкеты, переписка, файлы) одним ZIP.
    Пароль спрашиваем ещё раз: по украденной cookie весь архив не скачать."""
    if not security.login_limiter.allow(f"export|{user.id}") or not security.verify_password(password[:200], user.password_hash):
        return render(request, "account.html", user=user, status_code=400, error="account_delete_bad")
    data = gdpr.export_zip(db, user)
    audit(db, "account_exported", user_id=user.id)
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="solo-florentin-meine-daten.zip"', "Cache-Control": "no-store"})


@router.post("/account/delete", dependencies=[Depends(csrf_guard)])
def delete_account(
    request: Request,
    password: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    """DSGVO: удаление аккаунта вместе с делами, перепиской и файлами."""
    if not security.verify_password(password[:200], user.password_hash):
        return render(request, "account.html", user=user, status_code=400, error="account_delete_bad")
    # Платежи и счета хранятся в Stripe; у нас остаётся только обезличенная ссылка на платёж
    kept = [r for case in user.cases if (r := retention.forget_case(db, case))]
    case_ids = [c.id for c in user.cases]
    for cid in case_ids:
        files.delete_case_files(cid)
    if case_ids:
        # записи, которые ссылаются на дела без каскада: задачи сотрудников, участники ваучеров, звонки, клики
        db.execute(delete(StaffTask).where(StaffTask.case_id.in_(case_ids)))
        db.execute(update(PhoneCall).where(PhoneCall.case_id.in_(case_ids)).values(case_id=None))
        db.execute(update(InsuranceClick).where(InsuranceClick.case_id.in_(case_ids)).values(case_id=None))
    db.execute(update(InsuranceClick).where(InsuranceClick.user_id == user.id).values(user_id=None))
    # переписка в чате тоже персональные данные
    for conv in db.scalars(select(Conversation).where(Conversation.user_id == user.id)):
        db.delete(conv)
    uid = user.id
    db.delete(user)
    db.commit()
    audit(db, "account_deleted", user_id=uid, detail=f"kept:{len(kept)}")
    lang = current_lang(request)
    request.session.clear()
    request.session["lang"] = lang
    if kept:
        flash(request, "account_deleted_kept")
    else:
        flash(request, "account_deleted")
    return RedirectResponse("/", status_code=303)
