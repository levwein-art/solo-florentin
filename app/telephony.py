"""IP-телефония офиса: заготовка интеграции с Webex Calling (её видно в админке visumcenter.de: «Anrufe»,
«Telefonie», «Rückrufe», фильтр по Webex-пользователям).

Что делает модуль сейчас:
- принимает вебхук Webex `telephony_calls` (проверка подписи X-Spark-Signature), ведёт журнал звонков;
- срочный звонок (на экспресс-линию из TELEPHONY_URGENT_LINES) — сразу уведомление сотруднику в Telegram/WhatsApp;
- пропущенный входящий — запись «перезвонить» в панели и уведомление;
- заготовки исходящих действий (набрать номер, перевести звонок сотруднику) — в тестовом режиме только лог.

Что будет дальше (автоматизация): ИИ-оператор отвечает на типовые вопросы и ведёт к записи/анкете, а при
срочности или просьбе «соедините с человеком» вызывает escalate() — перевод на сотрудника плюс уведомление.
Провайдер-зависимые части собраны в функциях webex_*, остальное от провайдера не зависит.

В уведомлениях нет имени и полного номера звонящего (как и в задачах портала): только последние цифры и ссылка
в панель, где сотрудник видит номер после входа."""
import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, tasks
from .models import PhoneCall

log = logging.getLogger("visumcenter.telephony")

# Webex: «последнее» состояние звонка, после которого событий по нему уже не будет
_ENDED = {"disconnected"}


def enabled() -> bool:
    return config.TELEPHONY_PROVIDER == "webex"


def normalize_number(raw: str) -> str:
    """+49 69 611068 / 069611068 / 0049... → +4969611068. Немецкие номера без кода страны считаем +49."""
    digits = "".join(ch for ch in (raw or "") if ch.isdigit() or ch == "+")
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    elif digits.startswith("0"):
        digits = "+49" + digits[1:]
    return digits[:40]


def masked(number: str) -> str:
    n = normalize_number(number)
    return f"…{n[-3:]}" if len(n) > 3 else "скрыт"


# ---------- Webex: входящие события ----------

def webex_verify_signature(raw_body: bytes, header: str | None) -> bool:
    """Webex подписывает тело вебхука HMAC-SHA1 секретом, заданным при регистрации вебхука."""
    secret = config.WEBEX_WEBHOOK_SECRET
    if not secret or not header:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha1).hexdigest()
    return hmac.compare_digest(header.strip().lower(), expected)


@dataclass
class CallEvent:
    external_id: str
    event_type: str  # received, answered, disconnected, originated, forwarded, transferred ...
    state: str  # alerting, connected, held, disconnected ...
    direction: str  # in | out
    line: str  # кто в офисе: Webex personId (actorId) или номер линии
    remote_number: str
    remote_name: str
    at: datetime


def _ts(value) -> datetime:
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def webex_parse(payload: dict) -> CallEvent | None:
    """Событие вебхука resource=telephony_calls → CallEvent. Остальное игнорируем."""
    if not isinstance(payload, dict) or payload.get("resource") != "telephony_calls":
        return None
    data = payload.get("data") or {}
    call_id = str(data.get("callId") or data.get("id") or "").strip()
    if not call_id:
        return None
    remote = data.get("remoteParty") or {}
    personality = data.get("personality", "")
    return CallEvent(
        external_id=call_id[:200],
        event_type=str(data.get("eventType", "")),
        state=str(data.get("state", "")),
        direction="in" if personality == "terminator" else "out",
        line=str(payload.get("actorId") or data.get("personId") or "")[:200],
        remote_number="" if remote.get("privacyEnabled") else normalize_number(str(remote.get("number", ""))),
        remote_name=str(remote.get("name", ""))[:120],
        at=_ts(data.get("eventTimestamp") or data.get("created")),
    )


# ---------- журнал и правила ----------

def is_urgent(call: PhoneCall) -> bool:
    """Срочно: звонок на экспресс-линию. Сюда же позже: клиент с делом «экспресс» или сроком поездки < 3 дней,
    решение ИИ-оператора «нужен человек»."""
    if call.direction != "in" or not call.line:
        return False
    keys = {call.line, normalize_number(call.line)} - {""}
    urgent = set(config.TELEPHONY_URGENT_LINES) | {normalize_number(x) for x in config.TELEPHONY_URGENT_LINES}
    return bool(keys & (urgent - {""}))


def record(db: Session, ev: CallEvent) -> tuple[PhoneCall, list[str]]:
    """Учесть событие. Вернуть звонок и список действий для фоновой отправки: 'urgent', 'missed'."""
    call = db.scalar(select(PhoneCall).where(PhoneCall.external_id == ev.external_id))
    if call is None:
        call = PhoneCall(external_id=ev.external_id, provider="webex", direction=ev.direction, line=ev.line,
                         remote_number=ev.remote_number, remote_name=ev.remote_name, started_at=ev.at)
        db.add(call)
    call.state = ev.state or call.state
    call.remote_number = call.remote_number or ev.remote_number
    call.remote_name = call.remote_name or ev.remote_name
    if ev.event_type == "answered" or (ev.state == "connected" and call.answered_at is None):
        call.answered_at = call.answered_at or ev.at
    actions: list[str] = []
    if not call.urgent and is_urgent(call):
        call.urgent = True
    if call.urgent and call.alerted_at is None and call.answered_at is None and ev.state not in _ENDED:
        actions.append("urgent")
        call.alerted_at = datetime.now(timezone.utc)
    if ev.state in _ENDED or ev.event_type == "disconnected":
        call.ended_at = call.ended_at or ev.at
        if call.direction == "in" and call.answered_at is None and not call.missed:
            call.missed = True
            actions.append("missed")
    db.flush()
    return call, actions


def open_callbacks(db: Session) -> list[PhoneCall]:
    return list(db.scalars(select(PhoneCall).where(PhoneCall.missed.is_(True), PhoneCall.callback_done_at.is_(None))
                           .order_by(PhoneCall.urgent.desc(), PhoneCall.started_at)))


def alert_text(call: PhoneCall, action: str) -> str:
    head = "📞 Срочный звонок на экспресс-линию" if action == "urgent" else "📞 Пропущенный звонок — перезвонить"
    if action == "missed" and call.urgent:
        head = "🚨 Пропущен СРОЧНЫЙ звонок — перезвонить"
    return "\n".join([head, f"Номер {masked(call.remote_number)}", f"{config.PUBLIC_BASE_URL}/admin/calls"])


def notify(call: PhoneCall, actions: list[str]) -> int:
    return sum(tasks.send_staff_text(alert_text(call, a)) for a in actions)


# ---------- исходящие действия (тестовый режим по умолчанию) ----------

def _webex_post(path: str, body: dict) -> bool:
    if not config.TELEPHONY_LIVE:
        log.info("Телефония в тестовом режиме, не отправлено: POST %s %s", path, sorted(body))
        return False
    if not config.WEBEX_ACCESS_TOKEN:
        log.warning("Телефония: нет WEBEX_ACCESS_TOKEN")
        return False
    try:
        r = httpx.post(f"{config.WEBEX_API_BASE}{path}", json=body, timeout=15,
                       headers={"Authorization": f"Bearer {config.WEBEX_ACCESS_TOKEN}"})
    except httpx.HTTPError as e:
        log.error("Webex: сеть: %s", e)
        return False
    if r.status_code >= 400:
        log.error("Webex %s: %s %s", path, r.status_code, r.text[:200])
        return False
    return True


def dial(destination: str) -> bool:
    """Перезвонить клиенту с аппарата пользователя токена (Call Control API, `POST /telephony/calls/dial`).
    Для звонка «от имени» конкретного сотрудника нужен админский вариант API с параметром member —
    уточнить при подключении Service App."""
    number = normalize_number(destination)
    return bool(number) and _webex_post("/telephony/calls/dial", {"destination": number})


def escalate(call: PhoneCall) -> bool:
    """Срочный звонок, который держит автоматика, — перевести сотруднику (`POST /telephony/calls/divert`).
    Уведомление уходит в любом случае, даже если перевод не удался или выключен."""
    moved = bool(config.TELEPHONY_ESCALATE_TO) and _webex_post(
        "/telephony/calls/divert", {"callId": call.external_id, "destination": config.TELEPHONY_ESCALATE_TO})
    tasks.send_staff_text(alert_text(call, "urgent"))
    return moved


# ---------- статистика для панели ----------

PERIODS = {"today": "Сегодня", "7d": "7 дней", "30d": "30 дней", "all": "Всё время"}
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def _aware(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)  # SQLite отдаёт naive UTC


def stats(db: Session, period: str = "30d") -> dict:
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    berlin = ZoneInfo("Europe/Berlin")
    now = datetime.now(timezone.utc)
    stmt = select(PhoneCall)
    if period == "today":
        start = now.astimezone(berlin).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = stmt.where(PhoneCall.started_at >= start.astimezone(timezone.utc))
    elif period in ("7d", "30d"):
        stmt = stmt.where(PhoneCall.started_at >= now - timedelta(days=int(period[:-1])))
    calls = list(db.scalars(stmt))
    incoming = [c for c in calls if c.direction == "in"]
    durations = [(_aware(c.ended_at) - _aware(c.answered_at)).total_seconds() for c in calls
                 if c.answered_at and c.ended_at and c.ended_at >= c.answered_at]
    by_hour, by_day = [0] * 24, [0] * 7
    for c in incoming:
        local = _aware(c.started_at).astimezone(berlin)
        by_hour[local.hour] += 1
        by_day[local.weekday()] += 1
    missed = sum(1 for c in incoming if c.missed)
    peak = max(range(24), key=lambda h: by_hour[h]) if incoming else None
    return {
        "total": len(calls), "incoming": len(incoming), "outgoing": len(calls) - len(incoming),
        "answered": sum(1 for c in incoming if c.answered_at), "missed": missed,
        "missed_share": round(100 * missed / len(incoming)) if incoming else 0,
        "urgent": sum(1 for c in incoming if c.urgent),
        "talk_minutes": round(sum(durations) / 60), "avg_seconds": round(sum(durations) / len(durations)) if durations else 0,
        "peak_hour": peak, "hour_rows": [(h, by_hour[h]) for h in range(7, 20)],
        "by_day": list(zip(WEEKDAYS, by_day)), "max_hour": max(by_hour) or 1, "max_day": max(by_day) or 1,
    }


# ---------- регистрация вебхука в Webex ----------

def webhook_url() -> str:
    return f"{config.PUBLIC_BASE_URL}/webhooks/webex/calls"


def webex_register_webhook() -> tuple[bool, str]:
    """Создать в Webex вебхук telephony_calls на наш адрес (идемпотентно: существующий с тем же адресом не дублируется).
    Это только подписка на события звонков, звонками она не управляет."""
    if not config.WEBEX_ACCESS_TOKEN:
        return False, "Не задан access token Webex"
    if not config.WEBEX_WEBHOOK_SECRET:
        return False, "Не задан секрет вебхука"
    if not webhook_url().startswith("https://"):
        return False, "Webex принимает только https-адрес, проверьте PUBLIC_BASE_URL"
    auth = {"Authorization": f"Bearer {config.WEBEX_ACCESS_TOKEN}"}
    try:
        have = httpx.get(f"{config.WEBEX_API_BASE}/webhooks", headers=auth, timeout=15)
        if have.status_code < 400 and any(w.get("targetUrl") == webhook_url() and w.get("resource") == "telephony_calls"
                                          for w in have.json().get("items", [])):
            return True, "Вебхук уже зарегистрирован"
        r = httpx.post(f"{config.WEBEX_API_BASE}/webhooks", headers=auth, timeout=15, json={
            "name": "Visumcenter calls", "targetUrl": webhook_url(), "resource": "telephony_calls", "event": "all",
            "secret": config.WEBEX_WEBHOOK_SECRET, "ownedBy": "org"})
    except httpx.HTTPError as e:
        return False, f"Нет связи: {type(e).__name__}"
    if r.status_code >= 400:
        return False, f"Webex: ошибка {r.status_code}"
    return True, "Вебхук зарегистрирован"
