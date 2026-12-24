from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from . import catalog, chat, config, security
from .models import User
from .web import client_ip, csrf_guard, optional_user, render

router = APIRouter()


@router.get("/")
def landing(request: Request, user: User | None = Depends(optional_user)):
    by_key = {c["key"]: c for c in catalog.COUNTRIES}
    order = [k for k in catalog.PLACES if k in by_key] + [k for k in by_key if k not in catalog.PLACES]
    return render(request, "landing.html", user=user, countries=[by_key[k] for k in order], places=catalog.PLACES,
                  min_price=catalog.min_price)


@router.get("/services/{key}")
def service_page(key: str, request: Request, user: User | None = Depends(optional_user)):
    svc = catalog.get_service(key)
    if not svc:
        raise HTTPException(status_code=404, detail="not found")
    return render(request, "service.html", user=user, svc=svc)


LEGAL_PAGES = ("impressum", "datenschutz", "agb", "widerruf")


def _legal(request: Request, user: User | None, page: str):
    return render(request, f"legal/{page}.html", user=user, legal_final=config.LEGAL_FINAL,
                  chat_retention_days=config.CHAT_RETENTION_DAYS, session_days=config.SESSION_DAYS)


@router.get("/impressum")
def impressum(request: Request, user: User | None = Depends(optional_user)):
    return _legal(request, user, "impressum")


@router.get("/datenschutz")
def datenschutz(request: Request, user: User | None = Depends(optional_user)):
    return _legal(request, user, "datenschutz")


@router.get("/agb")
def agb(request: Request, user: User | None = Depends(optional_user)):
    return _legal(request, user, "agb")


@router.get("/widerruf")
def widerruf(request: Request, user: User | None = Depends(optional_user)):
    return _legal(request, user, "widerruf")


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/static/favicon.svg", status_code=301)


@router.get("/healthz")
def healthz():
    return {"ok": True}


@router.post("/api/public-chat", dependencies=[Depends(csrf_guard)])
async def public_chat(request: Request):
    """Публичный бот-продавец: без авторизации, без хранения, ПДн в модель не передаются."""
    if not security.public_chat_limiter.allow(client_ip(request)):
        return JSONResponse({"error": "rate"}, status_code=429)
    try:
        payload = await request.json()
    except ValueError:
        return JSONResponse({"error": "bad request"}, status_code=400)
    messages = payload.get("messages") if isinstance(payload, dict) else None
    if not isinstance(messages, list) or not messages or len(messages) > 50:
        return JSONResponse({"error": "bad request"}, status_code=400)
    history = [m for m in messages if isinstance(m, dict)]
    return chat.public_reply(history)


@router.get("/extension/privacy")
def extension_privacy(request: Request, user: User | None = Depends(optional_user)):
    """Политика конфиденциальности расширения Chrome (нужна для Chrome Web Store). Текст на английском и немецком."""
    return render(request, "extension_privacy.html", user=user)
