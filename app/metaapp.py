"""Демо-приложение meta.soloflorentin.de: то, что видят проверяющие Meta (App Review) и владелец.

Простой интерфейс на английском: вход через Facebook (страницы + Instagram) и через Threads, выбор страницы,
публикация тестового поста с карточкой-картинкой, отключение и удаление данных, политика, условия и
обработчики Meta (data deletion callback, deauthorize). Публикует теми же функциями, что и раздел «Маркетинг»."""
import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import config, marketing, slides
from .models import MetaConnection, MetaDeletion

FB_SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts", "business_management",
             "instagram_basic", "instagram_content_publish")
THREADS_SCOPES = ("threads_basic", "threads_content_publish")
HOST_PREFIX = "meta."


def is_meta_host(host: str) -> bool:
    return (host or "").split(":")[0].lower().startswith(HOST_PREFIX)


def facebook_ready() -> bool:
    return bool(config.META_APP_ID and config.META_APP_SECRET)


def threads_ready() -> bool:
    return bool(config.THREADS_APP_ID and config.THREADS_APP_SECRET)


# ---------- OAuth ----------

def facebook_login_url(redirect_uri: str, state: str) -> str:
    q = {"client_id": config.META_APP_ID, "redirect_uri": redirect_uri, "state": state,
         "response_type": "code"}
    # Facebook Login for Business: права задаёт конфигурация (config_id); без неё — обычный scope.
    if config.META_LOGIN_CONFIG_ID:
        q["config_id"] = config.META_LOGIN_CONFIG_ID
    else:
        q["scope"] = ",".join(FB_SCOPES)
    return f"https://www.facebook.com/{config.META_GRAPH_VERSION}/dialog/oauth?{urlencode(q)}"


def threads_login_url(redirect_uri: str, state: str) -> str:
    q = {"client_id": config.THREADS_APP_ID, "redirect_uri": redirect_uri, "state": state,
         "scope": ",".join(THREADS_SCOPES), "response_type": "code"}
    return f"https://threads.net/oauth/authorize?{urlencode(q)}"


def _save(db: Session, kind: str, external_id: str, name: str, data: dict) -> MetaConnection:
    conn = db.scalar(select(MetaConnection).where(MetaConnection.kind == kind, MetaConnection.external_id == external_id))
    if conn is None:
        conn = MetaConnection(kind=kind, external_id=external_id)
        db.add(conn)
    conn.name, conn.data, conn.updated_at = name[:200], data, datetime.now(timezone.utc)
    db.commit()
    return conn


def facebook_callback(db: Session, code: str, redirect_uri: str) -> MetaConnection:
    """code → токен пользователя → долгоживущий → страницы с их токенами и привязанным Instagram."""
    g = marketing._graph_base()
    short = marketing._call("GET", f"{g}/oauth/access_token", {
        "client_id": config.META_APP_ID, "client_secret": config.META_APP_SECRET,
        "redirect_uri": redirect_uri, "code": code})["access_token"]
    long = marketing._call("GET", f"{g}/oauth/access_token", {
        "grant_type": "fb_exchange_token", "client_id": config.META_APP_ID,
        "client_secret": config.META_APP_SECRET, "fb_exchange_token": short}).get("access_token", short)
    me = marketing._call("GET", f"{g}/me", {"fields": "id,name", "access_token": long})
    accounts = marketing._call("GET", f"{g}/me/accounts", {
        "fields": "id,name,access_token,instagram_business_account{id,username}", "access_token": long, "limit": 50})
    pages = []
    for p in accounts.get("data", []):
        ig = p.get("instagram_business_account") or {}
        pages.append({"id": p["id"], "name": p.get("name", ""), "token": p.get("access_token", ""),
                      "ig_id": ig.get("id", ""), "ig_username": ig.get("username", "")})
    return _save(db, "facebook", me["id"], me.get("name", ""), {"user_token": long, "pages": pages})


def threads_callback(db: Session, code: str, redirect_uri: str) -> MetaConnection:
    t = marketing.THREADS_BASE.removesuffix("/v1.0")
    short = marketing._call("POST", f"{t}/oauth/access_token", {
        "client_id": config.THREADS_APP_ID, "client_secret": config.THREADS_APP_SECRET,
        "grant_type": "authorization_code", "redirect_uri": redirect_uri, "code": code})
    long = marketing._call("GET", f"{t}/access_token", {
        "grant_type": "th_exchange_token", "client_secret": config.THREADS_APP_SECRET,
        "access_token": short["access_token"]})
    token = long.get("access_token", short["access_token"])
    me = marketing._call("GET", f"{marketing.THREADS_BASE}/me", {"fields": "id,username", "access_token": token})
    expires = datetime.now(timezone.utc) + timedelta(seconds=int(long.get("expires_in") or 3600))
    return _save(db, "threads", str(me["id"]), me.get("username", ""),
                 {"token": token, "expires": expires.isoformat(timespec="seconds")})


# ---------- публикация ----------

CARD_DIR = "metaapp"


def make_card(title: str, text: str) -> str:
    """Карточка-картинка 4:5 для тестового поста. Вернуть случайное имя файла (публичный URL /media/meta/<имя>)."""
    folder = config.DATA_DIR / CARD_DIR
    folder.mkdir(parents=True, exist_ok=True)
    name = secrets.token_urlsafe(18)
    jpg = slides.render([{"title": title[:120], "text": text[:300], "tag": "SOLO FLORENTIN"}], "en")[0]
    (folder / f"{name}.jpg").write_bytes(jpg)
    return name


def card_path(name: str) -> Path | None:
    if not name.replace("-", "").replace("_", "").isalnum():
        return None
    p = config.DATA_DIR / CARD_DIR / f"{name}.jpg"
    return p if p.exists() else None


def publish(conn_fb: MetaConnection | None, conn_th: MetaConnection | None, target: str, text: str,
            image_url: str | None) -> dict:
    """target: page:<id> | ig:<page id> | threads. Возвращает {ok, id | error}."""
    urls = [image_url] if image_url else []
    try:
        if target.startswith(("page:", "ig:")) and conn_fb is not None:
            page = next((p for p in conn_fb.data.get("pages", []) if p["id"] == target.split(":", 1)[1]), None)
            if page is None:
                return {"ok": False, "error": "Page not found"}
            if target.startswith("page:"):
                return {"ok": True, "id": marketing.fb_publish(page["id"], page["token"], text, urls)}
            if not page.get("ig_id"):
                return {"ok": False, "error": "No Instagram professional account is linked to this Page"}
            return {"ok": True, "id": marketing.ig_publish(page["ig_id"], page["token"], text, urls)}
        if target == "threads" and conn_th is not None:
            return {"ok": True, "id": marketing.threads_publish(conn_th.external_id, conn_th.data["token"], text[:500], urls)}
    except marketing.MetaError as e:
        return {"ok": False, "error": str(e)[:300]}
    return {"ok": False, "error": "Not connected"}


# ---------- удаление данных ----------

def parse_signed_request(raw: str, secret: str) -> dict | None:
    """signed_request от Meta: base64url(подпись).base64url(JSON), подпись HMAC-SHA256 секретом приложения."""
    try:
        sig_b64, payload_b64 = raw.split(".", 1)

        def unb64(s: str) -> bytes:
            return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

        expected = hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).digest()
        if not secret or not hmac.compare_digest(unb64(sig_b64), expected):
            return None
        data = json.loads(unb64(payload_b64))
        return data if isinstance(data, dict) and data.get("algorithm", "").upper() == "HMAC-SHA256" else None
    except (ValueError, TypeError):
        return None


def delete_user(db: Session, external_id: str) -> int:
    n = db.execute(delete(MetaConnection).where(MetaConnection.external_id == external_id)).rowcount or 0
    db.commit()
    return n


def deletion_request(db: Session, raw: str) -> MetaDeletion | None:
    data = None
    for secret in {config.META_APP_SECRET, config.THREADS_APP_SECRET} - {""}:
        data = parse_signed_request(raw, secret)
        if data:
            break
    if not data or not data.get("user_id"):
        return None
    uid = str(data["user_id"])
    rec = MetaDeletion(code=secrets.token_hex(10), external_id=hashlib.sha256(uid.encode()).hexdigest()[:32],
                       removed=delete_user(db, uid))
    db.add(rec)
    db.commit()
    return rec



def cleanup(db: Session, days: int = 90) -> int:
    """Срок хранения из политики: подключения без использования и карточки старше 90 дней удаляются."""
    border = datetime.now(timezone.utc) - timedelta(days=days)
    n = db.execute(delete(MetaConnection).where(MetaConnection.updated_at < border)).rowcount or 0
    db.commit()
    folder = config.DATA_DIR / CARD_DIR
    if folder.exists():
        for f in folder.glob("*.jpg"):
            if datetime.fromtimestamp(f.stat().st_mtime, timezone.utc) < border:
                f.unlink(missing_ok=True)
    return n


# ---------- перенос входа в «Маркетинг» ----------

def import_to_marketing(db: Session, user_id: str | None = None) -> tuple[bool, str]:
    """Взять токены последнего входа на meta.soloflorentin.de и записать их в «Подключения → Meta»,
    чтобы раздел «Маркетинг» публиковал от имени страницы, Instagram и Threads. Значения токенов не возвращаются."""
    from . import integrations  # integrations импортирует marketing; здесь — без цикла

    done: list[str] = []
    fb = db.scalars(select(MetaConnection).where(MetaConnection.kind == "facebook")
                    .order_by(MetaConnection.updated_at.desc())).first()
    pages = (fb.data or {}).get("pages", []) if fb else []
    page = next((p for p in pages if p.get("ig_id")), None) or (pages[0] if len(pages) == 1 else None)
    if page and page.get("token"):
        integrations.set_value(db, "META_PAGE_ID", str(page["id"]), user_id)
        integrations.set_value(db, "META_PAGE_TOKEN", page["token"], user_id)
        done.append(f"страница {page.get('name') or page['id']}")
        if page.get("ig_id"):
            integrations.set_value(db, "META_IG_USER_ID", str(page["ig_id"]), user_id)
            done.append(f"Instagram @{page.get('ig_username') or page['ig_id']}")
    th = db.scalars(select(MetaConnection).where(MetaConnection.kind == "threads")
                    .order_by(MetaConnection.updated_at.desc())).first()
    if th and (th.data or {}).get("token"):
        integrations.set_value(db, "THREADS_USER_ID", th.external_id, user_id)
        integrations.set_value(db, "THREADS_TOKEN", th.data["token"], user_id)
        integrations.set_value(db, "THREADS_TOKEN_EXPIRES", th.data.get("expires", ""), user_id)
        done.append(f"Threads @{th.name or th.external_id}")
    if not done:
        return False, "Нет входа на meta.soloflorentin.de: сначала войдите через Facebook и Threads"
    return True, "Перенесено: " + ", ".join(done)
