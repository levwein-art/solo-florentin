"""IP-телефония офиса. Старый проект работает на облачной АТС Placetel (Webex — через неё же);
поддержаны оба провайдера: Placetel Notify API и Webex Calling.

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

from . import config, journey, tasks
from .brand import BRAND
from .models import PhoneCall

log = logging.getLogger("visumcenter.telephony")

# Webex: «последнее» состояние звонка, после которого событий по нему уже не будет
_ENDED = {"disconnected"}


PROVIDERS = ("off", "placetel", "webex")


def enabled() -> bool:
    return config.TELEPHONY_PROVIDER in ("placetel", "webex")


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
    duration: int | None = None  # Placetel HungUp: секунд разговора (0 — не принят)
    provider: str = "webex"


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


# ---------- Placetel: входящие события (Notify API) ----------

PLACETEL_EVENTS = {  # событие Placetel → (тип события, состояние)
    "IncomingCall": ("received", "alerting"),
    "OutgoingCall": ("originated", "connecting"),
    "CallAccepted": ("answered", "connected"),
    "HungUp": ("disconnected", "disconnected"),
}


def placetel_verify_signature(raw_body: bytes, header: str | None) -> bool:
    """Placetel подписывает тело HMAC-SHA256 общим секретом из «Externe APIs» (заголовок X-PLACETEL-SIGNATURE)."""
    secret = config.PLACETEL_NOTIFY_SECRET
    if not secret or not header:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.strip().lower(), expected)


def placetel_parse(form: dict) -> CallEvent | None:
    """Форма Notify API (event, from, to, call_id, direction, peer, type, duration) → CallEvent."""
    kind = PLACETEL_EVENTS.get(str(form.get("event", "")))
    call_id = str(form.get("call_id", "")).strip()
    if kind is None or not call_id:
        return None
    direction = "out" if form.get("direction") == "out" or form.get("event") == "OutgoingCall" else "in"
    ours, theirs = (form.get("to", ""), form.get("from", "")) if direction == "in" else (form.get("from", ""), form.get("to", ""))
    theirs = "" if str(theirs).lower() in ("", "anonymous") else normalize_number(str(theirs))
    try:
        duration = int(form.get("duration")) if form.get("duration") not in (None, "") else None
    except ValueError:
        duration = None
    return CallEvent(external_id=call_id[:200], event_type=kind[0], state=kind[1], direction=direction,
                     line=normalize_number(str(ours)) or str(ours)[:200], remote_number=theirs, remote_name="",
                     at=datetime.now(timezone.utc), duration=duration, provider="placetel")


def placetel_route(call: PhoneCall) -> str:
    """Ответ на IncomingCall, если в Placetel у номера маршрут «External API». Пустая строка — Placetel ведёт
    звонок по своему обычному маршруту. Срочный звонок в рабочем режиме сразу переводим сотруднику.
    Сюда же позже: ИИ-оператор (Forward на номер голосового бота)."""
    if not (config.TELEPHONY_LIVE and call.urgent and config.TELEPHONY_ESCALATE_TO):
        return ""
    from xml.sax.saxutils import escape
    return (f'<?xml version="1.0" encoding="UTF-8"?><Response><Forward><Target ringtime="45">'
            f"<Number>{escape(config.TELEPHONY_ESCALATE_TO)}</Number></Target></Forward></Response>")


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
        call = PhoneCall(external_id=ev.external_id, provider=ev.provider, direction=ev.direction, line=ev.line,
                         remote_number=ev.remote_number, remote_name=ev.remote_name, started_at=ev.at)
        db.add(call)
    call.state = ev.state or call.state
    call.remote_number = call.remote_number or ev.remote_number
    call.remote_name = call.remote_name or ev.remote_name
    if ev.event_type == "answered" or (ev.state == "connected" and call.answered_at is None):
        call.answered_at = call.answered_at or ev.at
    if ev.duration and call.answered_at is None:  # Placetel сообщает длительность только в конце
        from datetime import timedelta
        call.answered_at = ev.at - timedelta(seconds=ev.duration)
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
    journey.link_call(db, call)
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

def webex_ensure_token(force: bool = False) -> bool:
    """Обновить access token Service App по refresh token, если он истекает в ближайшие 2 дня (или force).
    Новые токены сохраняются в «Подключениях» зашифрованными. Вернуть True, если токен обновлён."""
    if not (config.WEBEX_REFRESH_TOKEN and config.WEBEX_CLIENT_ID and config.WEBEX_CLIENT_SECRET):
        return False
    from datetime import timedelta
    expires = None
    if config.WEBEX_TOKEN_EXPIRES:
        try:
            expires = _aware(datetime.fromisoformat(config.WEBEX_TOKEN_EXPIRES))
        except ValueError:
            expires = None
    now = datetime.now(timezone.utc)
    if not force and config.WEBEX_ACCESS_TOKEN and expires and expires - now > timedelta(days=2):
        return False
    try:
        r = httpx.post(f"{config.WEBEX_API_BASE}/access_token", timeout=15, data={
            "grant_type": "refresh_token", "client_id": config.WEBEX_CLIENT_ID,
            "client_secret": config.WEBEX_CLIENT_SECRET, "refresh_token": config.WEBEX_REFRESH_TOKEN})
    except httpx.HTTPError as e:
        log.error("Webex: обновление токена, сеть: %s", e)
        return False
    if r.status_code >= 400:
        log.error("Webex: обновление токена: %s", r.status_code)
        return False
    d = r.json()
    from . import integrations
    from .db import SessionLocal
    with SessionLocal() as db:
        integrations.set_value(db, "WEBEX_ACCESS_TOKEN", d["access_token"])
        if d.get("refresh_token"):
            integrations.set_value(db, "WEBEX_REFRESH_TOKEN", d["refresh_token"])
        integrations.set_value(db, "WEBEX_TOKEN_EXPIRES",
                               (now + timedelta(seconds=int(d.get("expires_in", 1209600)))).isoformat(timespec="minutes"))
    log.info("Webex: access token обновлён")
    return True


def _webex_post(path: str, body: dict) -> bool:
    if not config.TELEPHONY_LIVE:
        log.info("Телефония в тестовом режиме, не отправлено: POST %s %s", path, sorted(body))
        return False
    webex_ensure_token()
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


def _placetel_post(path: str, body: dict) -> bool:
    if not config.TELEPHONY_LIVE:
        log.info("Телефония в тестовом режиме, не отправлено: POST %s %s", path, sorted(body))
        return False
    if not config.PLACETEL_API_TOKEN:
        log.warning("Телефония: нет PLACETEL_API_TOKEN")
        return False
    try:
        r = httpx.post(f"{config.PLACETEL_API_BASE}{path}", json=body, timeout=15,
                       headers={"Authorization": f"Bearer {config.PLACETEL_API_TOKEN}"})
    except httpx.HTTPError as e:
        log.error("Placetel: сеть: %s", e)
        return False
    if r.status_code >= 400:
        log.error("Placetel %s: %s %s", path, r.status_code, r.text[:200])
        return False
    return True


def dial(destination: str) -> bool:
    number = normalize_number(destination)
    if not number:
        return False
    if config.TELEPHONY_PROVIDER == "placetel":
        # Placetel: исходящий звонок с SIP-пользователя (сначала звонит аппарат сотрудника). Проверить на живом аккаунте.
        return bool(config.PLACETEL_SIPUID) and _placetel_post("/calls", {"sipuid": config.PLACETEL_SIPUID, "target": number})
    return webex_dial(number)


def webex_dial(destination: str) -> bool:
    """Перезвонить клиенту с аппарата пользователя токена (Call Control API, `POST /telephony/calls/dial`).
    Для звонка «от имени» конкретного сотрудника нужен админский вариант API с параметром member —
    уточнить при подключении Service App."""
    return _webex_post("/telephony/calls/dial", {"destination": destination})


def escalate(call: PhoneCall) -> bool:
    """Срочный звонок, который держит автоматика, — перевести сотруднику (Webex `divert`; у Placetel перевод
    делается ответом placetel_route на входящий звонок).
    Уведомление уходит в любом случае, даже если перевод не удался или выключен."""
    moved = bool(config.TELEPHONY_ESCALATE_TO) and config.TELEPHONY_PROVIDER == "webex" and _webex_post(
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
    provider = "placetel" if config.TELEPHONY_PROVIDER == "placetel" else "webex"
    return f"{config.PUBLIC_BASE_URL}/webhooks/{provider}/calls"


def webex_register_webhook() -> tuple[bool, str]:
    """Создать в Webex вебхук telephony_calls на наш адрес (идемпотентно: существующий с тем же адресом не дублируется).
    Это только подписка на события звонков, звонками она не управляет."""
    webex_ensure_token()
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
            "name": f"{BRAND} calls", "targetUrl": webhook_url(), "resource": "telephony_calls", "event": "all",
            "secret": config.WEBEX_WEBHOOK_SECRET, "ownedBy": "org"})
    except httpx.HTTPError as e:
        return False, f"Нет связи: {type(e).__name__}"
    if r.status_code >= 400:
        return False, f"Webex: ошибка {r.status_code}"
    return True, "Вебхук зарегистрирован"
