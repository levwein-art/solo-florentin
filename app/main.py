import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from . import config
from .brand import BRAND
from .db import SessionLocal, init_db
from . import blog, dialogs, integrations, journey, marketing, metaapp, reminders, retention, training
from .routes_admin import router as admin_router
from .routes_auth import router as auth_router
from .routes_cabinet import router as cabinet_router
from .routes_catalog import router as catalog_router
from .routes_chat import router as chat_router
from .routes_ext import router as ext_router
from .routes_inbox import router as inbox_router
from .routes_public import router as public_router
from .web import render

BASE = Path(__file__).resolve().parent


def _daily_cleanup() -> None:
    """Сроки хранения (DSGVO): анонимные чаты и заблокированные записи удалённых клиентов."""
    with SessionLocal() as db:
        dialogs.purge_old(db)
        retention.purge_expired(db)
        training.purge_originals(db)


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(24 * 3600)
        try:
            await asyncio.to_thread(_daily_cleanup)
        except Exception:  # noqa: BLE001 — очистка не должна ронять приложение
            logging.getLogger("visumcenter").exception("daily cleanup failed")


def _hourly_reminders() -> None:
    """Напоминания клиентам (только в рабочее время) и утренняя сводка сотрудникам (раз в день)."""
    with SessionLocal() as db:
        reminders.run(db)
        reminders.send_staff_digest(db)


async def _reminder_loop() -> None:
    while True:
        await asyncio.sleep(3600)
        try:
            await asyncio.to_thread(_hourly_reminders)
        except Exception:  # noqa: BLE001
            logging.getLogger("visumcenter").exception("reminders failed")


def _daily_blog() -> None:
    with SessionLocal() as db:
        log = logging.getLogger("visumcenter")
        log.info("blog daily run: %s", blog.run_daily(db))


async def _blog_loop() -> None:
    """Блог: первый прогон через 10 минут после старта (не мешаем запуску), дальше раз в сутки.
    Лимит статей в день считается по базе, поэтому перезапуски не плодят лишних статей."""
    await asyncio.sleep(600)
    while True:
        try:
            await asyncio.to_thread(_daily_blog)
        except Exception:  # noqa: BLE001
            logging.getLogger("visumcenter").exception("blog run failed")
        await asyncio.sleep(24 * 3600)


def _marketing_tick(daily: bool) -> None:
    with SessionLocal() as db:
        if daily:
            marketing.refresh_threads_token(db)
            metaapp.cleanup(db)
            drafts = marketing.autodraft(db)
            if drafts:
                logging.getLogger("visumcenter").info("marketing: %d new drafts", len(drafts))
        marketing.publish_due(db)


async def _marketing_loop() -> None:
    """Каждые 10 минут — одобренные посты, у которых наступило время (только в рабочем режиме);
    раз в сутки — черновики из новых статей блога и продление токена Threads."""
    await asyncio.sleep(900)
    last_day = None
    while True:
        today = datetime.now(timezone.utc).date()
        try:
            await asyncio.to_thread(_marketing_tick, today != last_day)
            last_day = today
        except Exception:  # noqa: BLE001
            logging.getLogger("visumcenter").exception("marketing run failed")
        await asyncio.sleep(600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    _daily_cleanup()
    with SessionLocal() as db:
        integrations.refresh(db)
        journey.backfill(db)
    loops = [asyncio.create_task(_cleanup_loop()), asyncio.create_task(_reminder_loop()), asyncio.create_task(_blog_loop()),
             asyncio.create_task(_marketing_loop())]
    yield
    for t in loops:
        t.cancel()


app = FastAPI(title=BRAND, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class MetaHostRewrite:
    """Запросы на meta.<домен> — демо-приложение для Meta: путь переписывается на /_meta/… (статика и /media — как есть)."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            host = dict(scope.get("headers") or []).get(b"host", b"").decode("latin-1")
            if metaapp.is_meta_host(host) and not scope["path"].startswith(("/static/", "/media/")):
                scope = dict(scope, path="/_meta" + scope["path"], meta_host=True)
                scope["raw_path"] = scope["path"].encode()
        await self.inner(scope, receive, send)

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; form-action 'self' https://checkout.stripe.com; base-uri 'none'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # Грубый предел размера запроса (точная проверка файла — в files.save_encrypted)
    length = request.headers.get("content-length")
    limit = (config.MAX_UPLOAD_MB + 1) * 1024 * 1024
    if request.url.path == "/admin/training":
        limit = (config.TRAINING_MAX_MB + 1) * 1024 * 1024
    if request.method in ("POST", "PUT", "PATCH") and length and length.isdigit() and int(length) > limit:
        return PlainTextResponse("Request too large", status_code=413)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
    if config.IS_PROD:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith(("/cabinet", "/cases", "/account", "/api/", "/admin")):
        response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(
    SessionMiddleware,
    secret_key=config.SECRET_KEY,
    session_cookie="vc_session",
    max_age=config.SESSION_DAYS * 24 * 3600,
    same_site="lax",
    https_only=config.COOKIE_SECURE,
)
app.add_middleware(MetaHostRewrite)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    is_api = request.url.path.startswith("/api/")
    if exc.status_code == 401 and not is_api:
        return RedirectResponse("/login", status_code=303)
    if is_api:
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
    if exc.status_code == 404:
        return render(request, "error.html", status_code=404, message="not_found")
    if exc.status_code == 403:
        return render(request, "error.html", status_code=403, message="err_csrf")
    return PlainTextResponse(str(exc.detail), status_code=exc.status_code)


app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
from .vouchers import router as voucher_router
app.include_router(voucher_router)
app.include_router(public_router)
from .routes_blog import router as blog_router
app.include_router(blog_router)
from .routes_marketing import router as marketing_router  # noqa: E402
app.include_router(marketing_router)
from .routes_metaapp import media_router as meta_media_router, router as metaapp_router  # noqa: E402
app.include_router(metaapp_router)
app.include_router(meta_media_router)
app.include_router(catalog_router)
app.include_router(auth_router)
app.include_router(cabinet_router)
app.include_router(chat_router)
app.include_router(inbox_router)
app.include_router(ext_router)
app.include_router(admin_router)
from .routes_devices import router as devices_router  # noqa: E402
app.include_router(devices_router)
from .routes_telephony import router as telephony_router
from .routes_training import router as training_router
app.include_router(telephony_router)
app.include_router(training_router)
from .routes_integrations import router as integrations_router
app.include_router(integrations_router)
