"""Подключения внешних сервисов из админки: суперадмин вводит ключи в панели, а не в .env на сервере.

Значения хранятся в таблице app_settings в зашифрованном виде (тот же Fernet-ключ, что и для документов).
При старте и после каждого сохранения они накладываются поверх config.* — модули и так читают config при
каждом вызове, поэтому ничего больше менять не нужно. Пустое поле в форме ключ не трогает; «Сбросить»
возвращает значение из окружения (.env). Секреты в панели никогда не показываются целиком.

Приложение работает одним процессом uvicorn; если процессов станет несколько, другим нужен refresh()."""
import logging
import secrets as _secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, files, mailer, partner_links, tickets
from .models import AppSetting

log = logging.getLogger("visumcenter.integrations")


@dataclass(frozen=True)
class Field:
    key: str  # имя атрибута в config
    label: str
    secret: bool = False
    kind: str = "str"  # str | list | bool | choice
    choices: tuple = ()
    hint: str = ""


@dataclass(frozen=True)
class Integration:
    slug: str
    title: str
    about: str
    fields: tuple = field(default_factory=tuple)
    checkable: bool = True


INTEGRATIONS: tuple[Integration, ...] = (
    Integration("telephony", "IP-телефония · общие правила",
                "Какой провайдер подключён и что считать срочным. Сейчас у офиса Placetel.",
                (Field("TELEPHONY_PROVIDER", "Провайдер", kind="choice", choices=("off", "placetel", "webex")),
                 Field("TELEPHONY_URGENT_LINES", "Срочные линии", kind="list",
                       hint="Наши номера (или Webex personId) через запятую: звонок на них — срочный"),
                 Field("TELEPHONY_ESCALATE_TO", "Кому переводить срочный звонок", hint="Номер или SIP-адрес сотрудника"),
                 Field("TELEPHONY_LIVE", "Рабочий режим: набор номера и перевод звонков через API", kind="bool")),
                checkable=False),
    Integration("placetel", "Placetel · облачная АТС",
                "Placetel → Einstellungen → Externe APIs: токен Web API и секрет Notify API. Адрес для Notify API — на странице «Телефония».",
                (Field("PLACETEL_API_TOKEN", "API token", secret=True),
                 Field("PLACETEL_NOTIFY_SECRET", "Секрет Notify API", secret=True),
                 Field("PLACETEL_SIPUID", "SIP-пользователь для «перезвонить»", hint="С какого аппарата набирать клиента"))),
    Integration("webex", "Webex Calling",
                "Токен Service App из Control Hub. Вебхук звонков регистрируется кнопкой на странице «Телефония».",
                (Field("WEBEX_CLIENT_ID", "Client ID (Service App)"),
                 Field("WEBEX_CLIENT_SECRET", "Client Secret", secret=True),
                 Field("WEBEX_ACCESS_TOKEN", "Access token", secret=True),
                 Field("WEBEX_REFRESH_TOKEN", "Refresh token", secret=True,
                       hint="С ним и Client ID/Secret access token обновляется автоматически"),
                 Field("WEBEX_TOKEN_EXPIRES", "Access token действует до", hint="Заполняется само при обновлении"),
                 Field("WEBEX_WEBHOOK_SECRET", "Секрет вебхука", secret=True, hint="Пусто — создастся при регистрации вебхука"))),
    Integration("telegram", "Telegram · уведомления сотрудникам",
                "Бот от @BotFather. Chat ID сотрудников — через запятую.",
                (Field("TELEGRAM_BOT_TOKEN", "Bot token", secret=True),
                 Field("STAFF_TELEGRAM_CHAT_IDS", "Chat ID сотрудников", kind="list"))),
    Integration("whatsapp", "WhatsApp Business (Cloud API)",
                "Данные из Meta for Developers → WhatsApp → API Setup.",
                (Field("WHATSAPP_NUMBER", "Публичный номер (для wa.me)"),
                 Field("WHATSAPP_PHONE_NUMBER_ID", "Phone number ID"),
                 Field("WHATSAPP_TOKEN", "Access token", secret=True),
                 Field("WHATSAPP_APP_SECRET", "App secret", secret=True),
                 Field("WHATSAPP_VERIFY_TOKEN", "Verify token вебхука", secret=True),
                 Field("STAFF_ALERT_WHATSAPP", "WhatsApp сотрудников для уведомлений", kind="list"))),
    Integration("stripe", "Stripe · онлайн-оплата",
                "Пока используем только тестовые ключи sk_test_… (рабочие включает владелец).",
                (Field("STRIPE_SECRET_KEY", "Secret key", secret=True),
                 Field("STRIPE_WEBHOOK_SECRET", "Webhook signing secret", secret=True))),
    Integration("insurance", "Страховки · партнёрские ссылки",
                "Номер агентуры HanseMerkur (adnr) — из партнёрской ссылки владельца; с ним кнопки «Страховка» ведут на "
                "онлайн-заключение HanseMerkur под этим номером. Awin — только если программа подключена через Awin.",
                (Field("HANSEMERKUR_ADNR", "HanseMerkur: номер агентуры (adnr)", hint="Только цифры"),
                 Field("AWIN_AFFILIATE_ID", "Awin: ID издателя (publisher ID)", hint="Только цифры")),
                checkable=False),
    Integration("tickets", "Билеты · партнёрские ссылки",
                "Вставьте готовую партнёрскую ссылку из кабинета партнёрской программы (Travelpayouts, Awin, …). "
                "Пусто — обычная ссылка без комиссии. Переходы считаются в «Партнёрские переходы».",
                tuple(Field(tickets.link_field(k), f"{p['name']}: партнёрская ссылка", hint="https://…")
                      for k, p in tickets.PARTNERS.items()),
                checkable=False),
    Integration("email", "Почта · напоминания клиентам",
                "SMTP-ящик офиса (например, info@…). Пока рабочий режим выключен, письма не уходят, "
                "напоминания приходят клиентам только в кабинет.",
                (Field("SMTP_HOST", "SMTP-сервер", hint="например, smtp.ionos.de"),
                 Field("SMTP_PORT", "Порт", hint="587 (STARTTLS) или 465 (SSL)"),
                 Field("SMTP_USER", "Логин"),
                 Field("SMTP_PASSWORD", "Пароль", secret=True),
                 Field("MAIL_FROM", "Адрес отправителя", hint="Solo Florentin <info@visumcenter.de>"),
                 Field("MAIL_LIVE", "Рабочий режим: письма уходят клиентам", kind="bool"))),
    Integration("meta", "Meta · Facebook, Instagram, Threads",
                "Приложение в developers.facebook.com (тип Business). Токен страницы подходит и для Instagram, "
                "если Instagram-аккаунт (Business) связан со страницей. Threads — отдельный токен из use case Threads API, "
                "он продлевается сам. Пока рабочий режим выключен, посты никуда не уходят.",
                (Field("META_APP_ID", "App ID"),
                 Field("META_APP_SECRET", "App secret", secret=True),
                 Field("META_LOGIN_CONFIG_ID", "Login configuration ID", hint="Facebook Login for Business → Configurations (для входа на meta.soloflorentin.de)"),
                 Field("META_PAGE_ID", "Facebook Page ID"),
                 Field("META_PAGE_TOKEN", "Page access token (долгоживущий)", secret=True),
                 Field("META_IG_USER_ID", "Instagram Business Account ID", hint="Graph API Explorer: <page-id>?fields=instagram_business_account"),
                 Field("THREADS_APP_ID", "Threads App ID", hint="Use case Threads → Settings: у Threads свой ID"),
                 Field("THREADS_APP_SECRET", "Threads App secret", secret=True),
                 Field("THREADS_USER_ID", "Threads user ID"),
                 Field("THREADS_TOKEN", "Threads access token (долгоживущий)", secret=True),
                 Field("THREADS_TOKEN_EXPIRES", "Threads token действует до", hint="Заполняется само при продлении"),
                 Field("MARKETING_AUTODRAFT", "Каждый день делать черновики каруселей из новых статей блога", kind="bool"),
                 Field("MARKETING_LIVE", "Рабочий режим: одобренные посты публикуются в соцсетях", kind="bool"))),
    Integration("google_ai", "Google AI · картинки для соцсетей",
                "Ключ из aistudio.google.com (нужен платный тариф для генерации картинок). Модель — Gemini image "
                "(Nano Banana); «Проверить» покажет, доступна ли она по этому ключу.",
                (Field("GOOGLE_AI_API_KEY", "API key", secret=True),
                 Field("GOOGLE_IMAGE_MODEL", "Модель картинок", hint="например, gemini-3.1-flash-image"))),
    Integration("anthropic", "Claude · ИИ-ассистент и проверка документов", "Ключ из console.anthropic.com.",
                (Field("ANTHROPIC_API_KEY", "API key", secret=True),
                 Field("ANTHROPIC_MODEL", "Модель"))),
)
FIELDS = {f.key: f for i in INTEGRATIONS for f in i.fields}
BY_SLUG = {i.slug: i for i in INTEGRATIONS}

# значения из окружения на момент запуска — к ним возвращает «Сбросить»
_ENV_DEFAULTS = {k: getattr(config, k) for k in FIELDS}


def _parse(f: Field, raw: str):
    raw = (raw or "").strip()
    if f.kind == "bool":
        return raw in ("1", "on", "true", "yes")
    if f.kind == "list":
        items = [x.strip() for x in raw.split(",") if x.strip()]
        return [x.replace("+", "") for x in items] if f.key == "STAFF_ALERT_WHATSAPP" else items
    if f.key in ("HANSEMERKUR_ADNR", "AWIN_AFFILIATE_ID") and raw and not raw.isdigit():
        raise ValueError(f.key)
    if f.key.startswith("TICKET_LINK_") and raw and not partner_links.is_https(raw):
        raise ValueError(f.key)
    if f.key == "SMTP_PORT" and raw and not raw.isdigit():
        raise ValueError(f.key)
    if f.key == "WHATSAPP_NUMBER":
        return raw.replace("+", "").replace(" ", "")
    if f.kind == "choice" and raw not in f.choices:
        raise ValueError(f.key)
    return raw


def _to_text(value) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, list):
        return ",".join(value)
    return str(value or "")


def _enc(text: str) -> str:
    return files._fernet().encrypt(text.encode()).decode()


def _dec(token: str) -> str:
    return files._fernet().decrypt(token.encode()).decode()


def refresh(db: Session) -> None:
    """Наложить сохранённые в БД значения поверх окружения."""
    stored = {s.key: s for s in db.scalars(select(AppSetting))}
    for key, f in FIELDS.items():
        s = stored.get(key)
        if s is None:
            setattr(config, key, _ENV_DEFAULTS[key])
            continue
        try:
            setattr(config, key, _parse(f, _dec(s.value)))
        except Exception as e:  # сменился ключ шифрования, битое значение — остаёмся на окружении
            log.error("Настройка %s не прочитана: %s", key, e)
            setattr(config, key, _ENV_DEFAULTS[key])


def save(db: Session, slug: str, form: dict, user_id: str) -> list[str]:
    """Сохранить поля одной интеграции. Пустой секрет не меняется. Вернуть список изменённых ключей."""
    changed = []
    for f in BY_SLUG[slug].fields:
        if form.get(f"reset_{f.key}"):
            row = db.get(AppSetting, f.key)
            if row is not None:
                db.delete(row)
                changed.append(f.key)
            continue
        raw = form.get(f.key)
        if f.kind == "bool":
            raw = "1" if raw else "0"
        elif raw is None or (f.secret and not str(raw).strip()):
            continue
        value = _parse(f, str(raw))
        if _to_text(value) == _to_text(getattr(config, f.key)):
            continue
        row = db.get(AppSetting, f.key) or AppSetting(key=f.key)
        row.value = _enc(_to_text(value))
        row.updated_at = datetime.now(timezone.utc)
        row.updated_by = user_id
        db.add(row)
        changed.append(f.key)
    db.commit()
    refresh(db)
    return changed


def set_value(db: Session, key: str, value: str, user_id: str | None = None) -> None:
    row = db.get(AppSetting, key) or AppSetting(key=key)
    row.value, row.updated_at, row.updated_by = _enc(value), datetime.now(timezone.utc), user_id
    db.add(row)
    db.commit()
    refresh(db)


def mask(value) -> str:
    text = _to_text(value)
    if not text:
        return ""
    return "••••" + text[-4:] if len(text) > 8 else "••••"


def view(db: Session) -> list[dict]:
    """Данные для страницы: что задано, откуда (панель/.env), секреты замаскированы."""
    stored = {s.key: s for s in db.scalars(select(AppSetting))}
    out = []
    for integ in INTEGRATIONS:
        rows = []
        for f in integ.fields:
            value = getattr(config, f.key)
            rows.append({"f": f, "value": "" if f.secret else _to_text(value), "masked": mask(value) if f.secret else "",
                         "set": bool(_to_text(value)) and _to_text(value) != "0", "source": "панель" if f.key in stored
                         else (".env" if _to_text(_ENV_DEFAULTS[f.key]) else ""), "row": stored.get(f.key),
                         "bool": bool(value) if f.kind == "bool" else None})
        keyed = [r for r in rows if r["f"].secret] or rows  # без секретов (партнёрские ID) — любое заданное поле
        out.append({"i": integ, "rows": rows, "configured": any(r["set"] for r in keyed)})
    return out


# ---------- проверка подключения (только чтение, ничего не отправляет клиентам) ----------

def check(slug: str) -> tuple[bool, str]:
    if slug not in _CHECKS:
        return False, "Для этого раздела проверки нет"
    try:
        return _CHECKS[slug]()
    except httpx.HTTPError as e:
        return False, f"Нет связи: {type(e).__name__}"


def _status(r: httpx.Response) -> str:
    return f"ошибка {r.status_code}"


def _check_webex():
    from . import telephony
    telephony.webex_ensure_token(force=not config.WEBEX_ACCESS_TOKEN)
    if not config.WEBEX_ACCESS_TOKEN:
        return False, "Не задан access token (или refresh token + Client ID/Secret)"
    r = httpx.get(f"{config.WEBEX_API_BASE}/people/me", timeout=15,
                  headers={"Authorization": f"Bearer {config.WEBEX_ACCESS_TOKEN}"})
    if r.status_code >= 400:
        return False, _status(r)
    return True, f"Подключено: {r.json().get('displayName', '')}".strip()


def _check_placetel():
    if not config.PLACETEL_API_TOKEN:
        return False, "Не задан API token"
    r = httpx.get(f"{config.PLACETEL_API_BASE}/me", timeout=15,
                  headers={"Authorization": f"Bearer {config.PLACETEL_API_TOKEN}"})
    if r.status_code >= 400:
        return False, _status(r)
    d = r.json() if isinstance(r.json(), dict) else {}
    return True, f"Подключено: {d.get('name') or d.get('email') or 'Placetel'}"


def _check_telegram():
    if not config.TELEGRAM_BOT_TOKEN:
        return False, "Не задан bot token"
    r = httpx.get(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/getMe", timeout=15)
    if r.status_code >= 400:
        return False, _status(r)
    return True, f"Бот @{(r.json().get('result') or {}).get('username', '')}"


def _check_whatsapp():
    if not (config.WHATSAPP_TOKEN and config.WHATSAPP_PHONE_NUMBER_ID):
        return False, "Не заданы token и phone number ID"
    r = httpx.get(f"https://graph.facebook.com/{config.WHATSAPP_GRAPH_VERSION}/{config.WHATSAPP_PHONE_NUMBER_ID}",
                  params={"fields": "display_phone_number,verified_name"}, timeout=15,
                  headers={"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"})
    if r.status_code >= 400:
        return False, _status(r)
    d = r.json()
    return True, f"Номер {d.get('display_phone_number', '')} · {d.get('verified_name', '')}"


def _check_stripe():
    key = config.STRIPE_SECRET_KEY
    if not key:
        return False, "Не задан secret key"
    r = httpx.get("https://api.stripe.com/v1/balance", auth=(key, ""), timeout=15)
    if r.status_code >= 400:
        return False, _status(r)
    live = r.json().get("livemode")
    return True, "⚠ РАБОЧИЙ ключ: реальные платежи!" if live else "Тестовый режим Stripe"


def _check_anthropic():
    if not config.ANTHROPIC_API_KEY:
        return False, "Не задан API key"
    r = httpx.get("https://api.anthropic.com/v1/models", timeout=15,
                  headers={"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"})
    return (False, _status(r)) if r.status_code >= 400 else (True, "Ключ принят")


def _check_meta():
    from . import marketing
    return marketing.check()


def _check_google_ai():
    from . import imagegen
    return imagegen.check()


_CHECKS = {"meta": _check_meta, "google_ai": _check_google_ai, "placetel": _check_placetel, "webex": _check_webex, "telegram": _check_telegram, "whatsapp": _check_whatsapp,
           "stripe": _check_stripe, "anthropic": _check_anthropic, "email": mailer.check}


def new_secret() -> str:
    return _secrets.token_urlsafe(32)
