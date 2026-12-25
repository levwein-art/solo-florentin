"""Настройки из переменных окружения. В prod обязательные секреты не имеют значений по умолчанию."""
import os
from pathlib import Path

from .brand import BRAND

BASE_DIR = Path(__file__).resolve().parent.parent
ENV = os.getenv("APP_ENV", "dev")
IS_PROD = ENV == "prod"

DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
SERVICES_DIR = BASE_DIR / "services"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'app.db'}")


def _require(name: str, dev_default: str) -> str:
    value = os.getenv(name)
    if value:
        return value
    if IS_PROD:
        raise RuntimeError(f"{name} должен быть задан в production")
    return dev_default


SECRET_KEY = _require("SECRET_KEY", "dev-only-insecure-secret-key-change-me")
# Ключ шифрования файлов (Fernet). В dev создаётся автоматически в DATA_DIR.
FILE_ENCRYPTION_KEY = os.getenv("FILE_ENCRYPTION_KEY", "")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

# WhatsApp Business Platform (Cloud API). Пусто — канал выключен, иконка на сайте скрыта.
WHATSAPP_NUMBER = os.getenv("WHATSAPP_NUMBER", "").replace("+", "").replace(" ", "")  # публичный номер для wa.me
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v23.0")
# Уведомления сотрудникам «нужна капча» / «готово к отправке» (app/tasks.py). Telegram надёжнее:
# WhatsApp доставляет свободный текст только в течение 24 часов после сообщения сотрудника на номер бизнеса.
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
STAFF_TELEGRAM_CHAT_IDS = [x.strip() for x in os.getenv("STAFF_TELEGRAM_CHAT_IDS", "").split(",") if x.strip()]
STAFF_ALERT_WHATSAPP = [x.strip().replace("+", "") for x in os.getenv("STAFF_ALERT_WHATSAPP", "").split(",") if x.strip()]
# Анонимные диалоги с сайта храним ограниченное время (DSGVO).
CHAT_RETENTION_DAYS = int(os.getenv("CHAT_RETENTION_DAYS", "30"))
# Голосовые сообщения: local — faster-whisper на нашем сервере, openai — API, off — выключено
WHISPER_BACKEND = os.getenv("WHISPER_BACKEND", "local")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
WHISPER_THREADS = int(os.getenv("WHISPER_THREADS", "2"))
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_TRANSCRIBE_MODEL = os.getenv("OPENAI_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")
# Проверка загруженных документов ИИ (тип, читаемость, срок паспорта, автозаполнение). 0 — выключить.
DOC_AI_CHECK = os.getenv("DOC_AI_CHECK", "1") == "1"
# Партнёрская сеть Awin (страховки): ID издателя после одобрения программы
AWIN_AFFILIATE_ID = os.getenv("AWIN_AFFILIATE_ID", "").strip()
# HanseMerkur напрямую: номер агентуры (adnr) из партнёрской ссылки владельца на онлайн-заключение договора.
# Задаётся в панели «Подключения» или в .env. Пусто — обычные ссылки на hansemerkur.de (или Awin).
HANSEMERKUR_ADNR = os.getenv("HANSEMERKUR_ADNR", "").strip()
# Stripe Checkout. Пусто — онлайн-оплата выключена, подача дела не требует оплаты.
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
# Ссылка на расширение в Chrome Web Store (после публикации); пусто — в админке ссылка на ZIP
EXT_STORE_URL = os.getenv("EXT_STORE_URL", "").strip()
# Почта для напоминаний клиентам (SMTP). MAIL_LIVE=0 — тестовый режим: письма не уходят, только запись в лог.
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = os.getenv("SMTP_PORT", "587").strip()
SMTP_USER = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
MAIL_FROM = os.getenv("MAIL_FROM", "").strip()
MAIL_LIVE = os.getenv("VC_MAIL_LIVE", "0") == "1"
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")

# Автоблог (app/blog.py, источники в services/_blog.yaml). BLOG_FETCH=1 — раз в день забирать новости из лент
# и писать черновики статей через ИИ (нужен ANTHROPIC_API_KEY). BLOG_AUTOPUBLISH=1 — публиковать без проверки
# сотрудником; по умолчанию 0: черновик ждёт кнопки «Опубликовать» в /admin/blog.
BLOG_FETCH = os.getenv("BLOG_FETCH", "1") == "1"
BLOG_AUTOPUBLISH = os.getenv("BLOG_AUTOPUBLISH", "0") == "1"

# Маркетинг (app/marketing.py): карусели и посты из блога → проверка сотрудником → Facebook, Instagram, Threads.
# MARKETING_LIVE=0 — тестовый режим: в соцсети ничего не уходит, панель показывает, что было бы отправлено.
# Ключи вводятся в /admin/integrations (разделы «Meta» и «Google AI»), а не в чат.
MARKETING_LIVE = os.getenv("MARKETING_LIVE", "0") == "1"
MARKETING_AUTODRAFT = os.getenv("MARKETING_AUTODRAFT", "1") == "1"  # черновики каруселей из новых статей блога
MARKETING_LANGS = [x.strip() for x in os.getenv("MARKETING_LANGS", "ru,de").split(",") if x.strip()]
META_GRAPH_VERSION = os.getenv("META_GRAPH_VERSION", "v23.0").strip()
META_APP_ID = os.getenv("META_APP_ID", "").strip()
META_APP_SECRET = os.getenv("META_APP_SECRET", "").strip()
META_LOGIN_CONFIG_ID = os.getenv("META_LOGIN_CONFIG_ID", "").strip()  # Facebook Login for Business → Configurations
META_PAGE_ID = os.getenv("META_PAGE_ID", "").strip()
META_PAGE_TOKEN = os.getenv("META_PAGE_TOKEN", "").strip()
META_IG_USER_ID = os.getenv("META_IG_USER_ID", "").strip()
THREADS_APP_ID = os.getenv("THREADS_APP_ID", "").strip()  # у use case Threads свой App ID и секрет
THREADS_APP_SECRET = os.getenv("THREADS_APP_SECRET", "").strip()
THREADS_USER_ID = os.getenv("THREADS_USER_ID", "").strip()
THREADS_TOKEN = os.getenv("THREADS_TOKEN", "").strip()
THREADS_TOKEN_EXPIRES = os.getenv("THREADS_TOKEN_EXPIRES", "").strip()
# Картинки для слайдов: Google Gemini (Nano Banana). Без ключа слайды рисуются в фирменных цветах.
GOOGLE_AI_API_KEY = os.getenv("GOOGLE_AI_API_KEY", "").strip()
GOOGLE_IMAGE_MODEL = os.getenv("GOOGLE_IMAGE_MODEL", "gemini-3.1-flash-image").strip()

# 1 — юридические тексты проверены юристом/владельцем: убрать плашку «ENTWURF»
LEGAL_FINAL = os.getenv("LEGAL_FINAL", "0") == "1"
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "10"))
# Записи работы сотрудников (psr.exe, до 100 снимков экрана): больше обычной загрузки, хранятся недолго
TRAINING_MAX_MB = int(os.getenv("TRAINING_MAX_MB", "60"))
TRAINING_KEEP_DAYS = int(os.getenv("TRAINING_KEEP_DAYS", "7"))  # не дольше; после разбора ИИ удаляется сразу
# Антивирус ClamAV (clamd). Пусто — не проверять. Если задан и недоступен, загрузка отклоняется.
CLAMAV_HOST = os.getenv("CLAMAV_HOST", "").strip()
CLAMAV_PORT = int(os.getenv("CLAMAV_PORT", "3310"))
SESSION_DAYS = int(os.getenv("SESSION_DAYS", "7"))
COOKIE_SECURE = IS_PROD
# Сотрудник видит паспорта всех клиентов: его сессия заканчивается после простоя (минуты)
STAFF_IDLE_MINUTES = int(os.getenv("STAFF_IDLE_MINUTES", "240"))
# Ключ расширения перестаёт работать через столько дней; сотрудник создаёт новый в админке
EXT_TOKEN_DAYS = int(os.getenv("EXT_TOKEN_DAYS", "90"))

# IP-телефония (у офиса Webex Calling, см. docs/TELEPHONY.md). off — модуль выключен, вебхук отвечает 404.
TELEPHONY_PROVIDER = os.getenv("TELEPHONY_PROVIDER", "off").strip().lower()
# 1 — разрешены исходящие вызовы API провайдера (набор номера, перевод). По умолчанию тестовый режим: только лог.
TELEPHONY_LIVE = os.getenv("VC_TELEPHONY_LIVE", "0") == "1"
PLACETEL_API_BASE = os.getenv("PLACETEL_API_BASE", "https://api.placetel.de/v2").rstrip("/")
PLACETEL_API_TOKEN = os.getenv("PLACETEL_API_TOKEN", "").strip()  # Placetel: Einstellungen → Externe APIs → Web API
PLACETEL_NOTIFY_SECRET = os.getenv("PLACETEL_NOTIFY_SECRET", "").strip()  # общий секрет Notify API
PLACETEL_SIPUID = os.getenv("PLACETEL_SIPUID", "").strip()  # SIP-пользователь, с которого набираем «перезвонить»
WEBEX_API_BASE = os.getenv("WEBEX_API_BASE", "https://webexapis.com/v1").rstrip("/")
WEBEX_ACCESS_TOKEN = os.getenv("WEBEX_ACCESS_TOKEN", "").strip()  # токен Service App из Control Hub
# Токен Service App живёт 14 дней; с client_id/secret и refresh token система обновляет его сама.
WEBEX_CLIENT_ID = os.getenv("WEBEX_CLIENT_ID", "").strip()
WEBEX_CLIENT_SECRET = os.getenv("WEBEX_CLIENT_SECRET", "").strip()
WEBEX_REFRESH_TOKEN = os.getenv("WEBEX_REFRESH_TOKEN", "").strip()
WEBEX_TOKEN_EXPIRES = os.getenv("WEBEX_TOKEN_EXPIRES", "").strip()  # ISO-время окончания access token
WEBEX_WEBHOOK_SECRET = os.getenv("WEBEX_WEBHOOK_SECRET", "").strip()
# Линии, звонок на которые всегда срочный (сразу уведомление сотруднику). По умолчанию экспресс-хотлайн.
TELEPHONY_URGENT_LINES = [x.strip() for x in os.getenv("TELEPHONY_URGENT_LINES", "+491623555000").split(",") if x.strip()]
# Webex personId/номер сотрудника, которому переводим срочный звонок из автоматики (пусто — только уведомление)
TELEPHONY_ESCALATE_TO = os.getenv("TELEPHONY_ESCALATE_TO", "").strip()

# Данные офиса. Бренд — app/brand.py; почта остаётся на домене visumcenter.de: у soloflorentin.de почты нет
OFFICE = {
    "name": BRAND,
    "address": "Oeder Weg 14, 60318 Frankfurt am Main",
    "phone": "069 61 10 68",
    "express": "0162 3555000",
    "email": "info@visumcenter.de",
    "hours": {"ru": "Пн–Пт, 09:00–14:00", "de": "Mo–Fr, 09:00–14:00", "en": "Mon–Fri, 09:00–14:00"},
    "since": 1998,
}
