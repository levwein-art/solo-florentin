"""Путь клиента: звонки, чаты и заказы одного человека в одной ленте.

Звонок привязывается к клиенту по номеру телефона. Номер из анкеты хранится зашифрованным, поэтому для поиска
у дела есть phone_key: HMAC от последних 10 цифр номера с ключом сервера. По нему нельзя восстановить номер,
но можно быстро найти дело по номеру звонящего. Ничего не записывается и не расшифровывается: только время,
направление, длительность и кто ответил (то, что и так приходит от телефонии).
"""
import hashlib
import hmac
from datetime import datetime, timezone

from sqlalchemy import event, or_, select
from sqlalchemy.orm import Session

from . import config
from .models import AuditLog, Case, Conversation, PhoneCall, TrainingRecording, User

KEY_DIGITS = 10  # хвост номера: одинаков для +49 170…, 0049 170… и 0170…
MIN_DIGITS = 7  # короче — это внутренний номер или мусор, не сопоставляем


def _digits(raw: str | None) -> str:
    return "".join(ch for ch in (raw or "") if ch.isdigit())


def phone_key(raw: str | None) -> str | None:
    d = _digits(raw)
    if len(d) < MIN_DIGITS:
        return None
    return hmac.new(config.SECRET_KEY.encode(), d[-KEY_DIGITS:].encode(), hashlib.sha256).hexdigest()[:32]


@event.listens_for(Case, "before_insert")
@event.listens_for(Case, "before_update")
def _set_phone_key(mapper, connection, case: Case) -> None:
    case.phone_key = phone_key((case.answers or {}).get("phone"))


def find_client(db: Session, number: str | None) -> tuple[Case | None, str | None]:
    """Дело и клиент по номеру: сначала анкеты (самое свежее дело), потом WhatsApp-диалоги с привязанным клиентом."""
    key = phone_key(number)
    if not key:
        return None, None
    case = db.scalar(select(Case).where(Case.phone_key == key).order_by(Case.updated_at.desc()).limit(1))
    if case:
        return case, case.user_id
    tail = _digits(number)[-KEY_DIGITS:]
    conv = db.scalar(select(Conversation).where(Conversation.channel == "whatsapp", Conversation.user_id.is_not(None),
                                                Conversation.wa_id.like(f"%{tail}"))
                     .order_by(Conversation.last_message_at.desc()).limit(1))
    return None, (conv.user_id if conv else None)


def link_call(db: Session, call: PhoneCall) -> bool:
    """Привязать звонок к клиенту, если ещё не привязан. Ручную привязку сотрудника не трогаем."""
    if call.user_id or call.case_id:
        return False
    case, user_id = find_client(db, call.remote_number)
    if not user_id:
        return False
    call.user_id = user_id
    call.case_id = case.id if case else None
    return True


def relink(db: Session, limit: int = 2000) -> int:
    """Привязать прошлые звонки, которые пришли до того, как клиент оставил номер. Вернуть число привязанных."""
    calls = db.scalars(select(PhoneCall).where(PhoneCall.user_id.is_(None), PhoneCall.case_id.is_(None),
                                               PhoneCall.remote_number != "")
                       .order_by(PhoneCall.started_at.desc()).limit(limit))
    n = sum(link_call(db, c) for c in calls)
    if n:
        db.commit()
    return n


def backfill(db: Session) -> int:
    """При старте: посчитать phone_key для старых дел (до появления колонки) и привязать звонки."""
    n = 0
    for case in db.scalars(select(Case).where(Case.phone_key.is_(None))):
        key = phone_key((case.answers or {}).get("phone"))
        if key:
            case.phone_key = key
            n += 1
    if n:
        db.commit()
    relink(db)
    return n


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _call_title(c: PhoneCall) -> str:
    if c.direction == "out":
        return "Мы позвонили"
    if c.missed:
        return "Пропущенный звонок" + (" (перезвонили)" if c.callback_done_at else "")
    return "Позвонил(а) в офис"


def _call_detail(c: PhoneCall) -> str:
    parts = []
    if c.answered_at and c.ended_at:
        sec = max(0, int((_aware(c.ended_at) - _aware(c.answered_at)).total_seconds()))
        parts.append(f"разговор {sec // 60}:{sec % 60:02d}")
    if c.urgent:
        parts.append("экспресс-линия")
    if c.line:
        parts.append(f"линия {c.line[:40]}")
    return ", ".join(parts)


STATUS_RU = {"draft": "черновик", "collecting": "сбор данных", "review": "на проверке", "needs_info": "нужны данные",
             "submitted": "подано", "done": "завершено", "cancelled": "отменено"}


def timeline(db: Session, user: User, title_of=lambda key: key) -> list[dict]:
    """Все известные шаги клиента по времени, новые сверху. title_of(service_key) даёт название услуги."""
    cases = list(db.scalars(select(Case).where(Case.user_id == user.id)))
    case_ids = [c.id for c in cases]
    items: list[dict] = [{"at": user.created_at, "kind": "account", "title": "Регистрация на сайте", "detail": "", "href": ""}]

    for conv in db.scalars(select(Conversation).where(Conversation.user_id == user.id)):
        items.append({"at": conv.created_at, "kind": "chat", "href": f"/admin/inbox/{conv.id}",
                      "title": "Написал(а) в WhatsApp" if conv.channel == "whatsapp" else "Написал(а) в чат на сайте",
                      "detail": f"сообщений: {len(conv.messages)}"})

    call_filter = PhoneCall.user_id == user.id
    if case_ids:
        call_filter = or_(call_filter, PhoneCall.case_id.in_(case_ids))
    for c in db.scalars(select(PhoneCall).where(call_filter)):
        items.append({"at": c.started_at, "kind": "call", "title": _call_title(c), "detail": _call_detail(c),
                      "href": f"/admin/cases/{c.case_id}" if c.case_id else ""})

    for case in cases:
        name = title_of(case.service_key)
        href = f"/admin/cases/{case.id}"
        items.append({"at": case.created_at, "kind": "case", "title": f"Начат заказ: {name}", "detail": "", "href": href})
        if case.submitted_at:
            items.append({"at": case.submitted_at, "kind": "case", "title": f"Отправил(а) заказ: {name}", "detail": "", "href": href})
        if case.paid_at:
            items.append({"at": case.paid_at, "kind": "pay", "title": f"Оплатил(а): {name}",
                          "detail": f"{case.price_eur} €" if case.price_eur else "", "href": href})
    if case_ids:
        for r in db.scalars(select(TrainingRecording).where(TrainingRecording.case_id.in_(case_ids))):
            items.append({"at": r.recorded_at or r.created_at, "kind": "work", "title": f"Сотрудник оформлял: {r.title}",
                          "detail": f"шагов: {len(r.steps or [])}", "href": f"/admin/training/{r.id}"})
        for a in db.scalars(select(AuditLog).where(AuditLog.case_id.in_(case_ids), AuditLog.action == "staff_status_changed")):
            new = (a.detail or "").split("->")[-1]
            items.append({"at": a.created_at, "kind": "status", "title": f"Статус: {STATUS_RU.get(new, new)}", "detail": "",
                          "href": f"/admin/cases/{a.case_id}"})

    for it in items:
        it["at"] = _aware(it["at"])
    items.sort(key=lambda it: it["at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return items


def summary(items: list[dict]) -> dict:
    """Короткая сводка для шапки: сколько звонков, первый контакт и каким каналом пришёл человек."""
    calls = [i for i in items if i["kind"] == "call"]
    contacts = [i for i in items if i["kind"] in ("call", "chat", "account")]
    first = min(contacts, key=lambda i: i["at"]) if contacts else None
    channel = {"call": "звонок", "chat": "чат", "account": "сайт"}.get(first["kind"]) if first else ""
    return {"calls": len(calls), "missed": sum("Пропущенный" in i["title"] for i in calls),
            "first_at": first["at"] if first else None, "first_channel": channel}
