"""Письма клиентам: пока только напоминания по делам (app/reminders.py).

Письмо короткое и без чувствительных данных: текст напоминания (даты, названия документов) и ссылка на дело.
Всё остальное клиент видит в кабинете после входа. Подключение — в админке «Подключения → Почта».
Пока не включён рабочий режим (VC_MAIL_LIVE / галочка в панели), письма не уходят: только запись в лог
и в журнал отправленных (SENT_TEST, для проверки в тестах и панели)."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from . import config
from .brand import BRAND

log = logging.getLogger("visumcenter.mail")

SUBJECT = {"ru": f"{BRAND}: напоминание по вашему заказу", "de": f"{BRAND}: Erinnerung zu Ihrer Bestellung",
           "en": f"{BRAND}: reminder about your order"}
GREETING = {"ru": "Здравствуйте{name}!", "de": "Guten Tag{name},", "en": "Hello{name},"}
OPEN = {"ru": "Открыть дело", "de": "Vorgang öffnen", "en": "Open your case"}
FOOTER = {"ru": "Напоминания по почте можно выключить в личном кабинете, раздел «Аккаунт».",
          "de": "E-Mail-Erinnerungen können Sie im Kundenkonto unter „Konto“ abschalten.",
          "en": "You can turn off e-mail reminders in your account settings."}

SENT_TEST: list[dict] = []  # письма тестового режима (последние 50)


def configured() -> bool:
    return bool(config.SMTP_HOST and config.MAIL_FROM)


def _port() -> int:
    try:
        return int(config.SMTP_PORT or 587)
    except ValueError:
        return 587


def build(to: str, lang: str, name: str, items: list[tuple[str, str]]) -> EmailMessage:
    """items: [(текст напоминания, ссылка на дело)]."""
    lang = lang if lang in SUBJECT else "de"
    msg = EmailMessage()
    msg["Subject"] = SUBJECT[lang]
    msg["From"] = config.MAIL_FROM or config.OFFICE["email"]
    msg["To"] = to
    lines = [GREETING[lang].format(name=f", {name}" if name and lang != "de" else (f" {name}" if name else "")), ""]
    for text, url in items:
        lines += [text, f"{OPEN[lang]}: {url}", ""]
    o = config.OFFICE
    lines += ["—", o["name"], o["address"], f"Tel. {o['phone']} · {o['hours'].get(lang, o['hours']['de'])}", "", FOOTER[lang]]
    msg.set_content("\n".join(lines))
    return msg


def send(msg: EmailMessage) -> bool:
    if not config.MAIL_LIVE or not configured():
        SENT_TEST.append({"to": msg["To"], "subject": msg["Subject"], "body": msg.get_content()})
        del SENT_TEST[:-50]
        log.info("mail (test mode, not sent): %s", msg["Subject"])
        return False
    try:
        port = _port()
        if port == 465:
            with smtplib.SMTP_SSL(config.SMTP_HOST, port, context=ssl.create_default_context(), timeout=20) as s:
                if config.SMTP_USER:
                    s.login(config.SMTP_USER, config.SMTP_PASSWORD)
                s.send_message(msg)
        else:
            with smtplib.SMTP(config.SMTP_HOST, port, timeout=20) as s:
                s.starttls(context=ssl.create_default_context())
                if config.SMTP_USER:
                    s.login(config.SMTP_USER, config.SMTP_PASSWORD)
                s.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException) as e:
        log.error("mail failed: %s", type(e).__name__)
        return False


def send_reminder(user, items) -> bool:
    """items: [(Case, текст)] одного клиента — одним письмом."""
    lang = user.lang if user.lang in SUBJECT else "de"
    links = [(text, f"{config.PUBLIC_BASE_URL}/cases/{case.id}") for case, text in items]
    return send(build(user.email, lang, (user.full_name or "").strip()[:60], links))


def check() -> tuple[bool, str]:
    """Проверка подключения из админки: соединение, TLS и вход, без отправки писем."""
    if not configured():
        return False, "Не заданы сервер и адрес отправителя"
    try:
        port = _port()
        if port == 465:
            s = smtplib.SMTP_SSL(config.SMTP_HOST, port, context=ssl.create_default_context(), timeout=15)
        else:
            s = smtplib.SMTP(config.SMTP_HOST, port, timeout=15)
            s.starttls(context=ssl.create_default_context())
        with s:
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
        return True, f"Подключено: {config.SMTP_HOST}:{port}" + ("" if config.MAIL_LIVE else " · тестовый режим, письма не уходят")
    except smtplib.SMTPAuthenticationError:
        return False, "Неверный логин или пароль"
    except (OSError, smtplib.SMTPException) as e:
        return False, f"Нет связи: {type(e).__name__}"
