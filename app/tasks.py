"""Задачи для человека на портале: капча, вход, оплата, финальная отправка.

Цель проекта: всё остальное делает система, а сотрудника зовут только на эти шаги. Расширение (а позже
серверная автоматизация) создаёт задачу, она появляется вверху панели и уходит уведомлением в Telegram
или WhatsApp. В уведомлении нет имён и паспортных данных, только номер дела, страна и что сделать.
Ссылка на страницу портала работает на том компьютере, где открыта сессия портала."""
import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import catalog, config, whatsapp
from .brand import BRAND
from .models import Case, StaffTask

log = logging.getLogger(__name__)

KINDS = {
    "captcha": "Пройдите капчу",
    "login": "Войдите на портал / код подтверждения",
    "payment": "Оплатите сбор",
    "ready": "Проверьте и нажмите «Отправить»",
    "other": "Нужен сотрудник",
}


def _safe_url(url: str) -> str:
    url = (url or "").strip()[:500]
    return url if url.startswith("https://") else ""


def open_tasks(db: Session) -> list[StaffTask]:
    return list(db.scalars(select(StaffTask).where(StaffTask.done_at.is_(None)).order_by(StaffTask.created_at)))


def create(db: Session, case: Case, kind: str, url: str = "", note: str = "", by: str | None = None) -> tuple[StaffTask, bool]:
    """Создать задачу или обновить открытую того же вида по этому делу. Вернуть (задача, новая ли)."""
    if kind not in KINDS:
        raise ValueError(kind)
    task = db.scalar(select(StaffTask).where(StaffTask.case_id == case.id, StaffTask.kind == kind,
                                             StaffTask.done_at.is_(None)))
    fresh = task is None
    if fresh:
        task = StaffTask(case_id=case.id, kind=kind, created_by=by)
        db.add(task)
    task.url = _safe_url(url) or task.url or ""
    task.note = (note or "").strip()[:300]
    db.flush()
    return task, fresh


def finish(task: StaffTask, by: str) -> None:
    task.done_at = datetime.now(timezone.utc)
    task.done_by = by


def message(task: StaffTask) -> str:
    svc = catalog.get_service(task.case.service_key) if task.case else None
    title = catalog.loc(svc["title"], "ru") if svc else ""
    lines = [f"🔔 {BRAND}: {KINDS[task.kind]}", f"Дело {task.case_id[:8]} · {title}".strip(" ·")]
    if task.note:
        lines.append(task.note)
    lines.append(f"{config.PUBLIC_BASE_URL}/admin#tasks")
    return "\n".join(lines)


def notify_staff(task: StaffTask) -> int:
    """Отправить уведомление по задаче всем настроенным получателям."""
    return send_staff_text(message(task))


def send_staff_text(text: str) -> int:
    """Отправить текст сотрудникам в Telegram/WhatsApp. Вернуть число успешных отправок (ошибки только в лог).
    Общий канал для задач портала и для телефонии (срочные и пропущенные звонки)."""
    sent = 0
    if config.TELEGRAM_BOT_TOKEN:
        for chat_id in config.STAFF_TELEGRAM_CHAT_IDS:
            try:
                r = httpx.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
                               json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True}, timeout=15)
                if r.status_code < 400:
                    sent += 1
                else:
                    log.error("Telegram: %s %s", r.status_code, r.text[:200])
            except httpx.HTTPError as e:
                log.error("Telegram: сеть: %s", e)
    for wa_id in config.STAFF_ALERT_WHATSAPP:
        sent += int(whatsapp.send_text(wa_id, text))
    if not sent:
        log.warning("Уведомление сотруднику не отправлено: не настроены TELEGRAM_* / STAFF_ALERT_WHATSAPP")
    return sent
