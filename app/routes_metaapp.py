"""Страницы демо-приложения на meta.soloflorentin.de. Middleware в main.py переписывает путь запросов с этого
домена на /_meta/…, поэтому с основного домена эти страницы недоступны (404)."""
import secrets

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, metaapp
from .db import get_db
from .models import MetaConnection, MetaDeletion
from .web import csrf_guard, render

router = APIRouter(prefix="/_meta", include_in_schema=False)
# Оператор приложения — как в Impressum основного сайта
COMPANY = "SOLO FLORENTIN Showbusiness- und Verlagsgesellschaft mbH, trading as “Visumcenter”"


def _host_only(request: Request) -> None:
    if not request.scope.get("meta_host"):
        raise HTTPException(status_code=404, detail="not found")


def _base(request: Request) -> str:
    return f"https://{request.headers.get('host', '')}" if config.IS_PROD else str(request.base_url).rstrip("/")


def _conns(request: Request, db: Session) -> tuple[MetaConnection | None, MetaConnection | None]:
    ids = request.session.get("meta_conn", {})
    fb = db.get(MetaConnection, ids["facebook"]) if ids.get("facebook") else None
    th = db.get(MetaConnection, ids["threads"]) if ids.get("threads") else None
    return fb, th


def _page(request: Request, name: str, page: str = "", **ctx):
    tpl = f"legal/{page}.html" if name == "legal" else f"meta/{name}.html"
    return render(request, tpl, user=None, app_name="Solo Florentin Social", base_tpl="meta/base.html",
                  legal_final=config.LEGAL_FINAL, chat_retention_days=config.CHAT_RETENTION_DAYS,
                  session_days=config.SESSION_DAYS, company=COMPANY, **ctx)


@router.get("/", dependencies=[Depends(_host_only)])
def home(request: Request, db: Session = Depends(get_db)):
    fb, th = _conns(request, db)
    return _page(request, "home", fb=fb, th=th, fb_ready=metaapp.facebook_ready(), th_ready=metaapp.threads_ready(),
                 scopes=metaapp.FB_SCOPES, th_scopes=metaapp.THREADS_SCOPES, result=request.session.pop("meta_result", None),
                 card=request.session.get("meta_card"))


@router.get("/login/{kind}", dependencies=[Depends(_host_only)])
def login(kind: str, request: Request):
    if kind not in ("facebook", "threads"):
        raise HTTPException(status_code=404, detail="not found")
    state = secrets.token_urlsafe(24)
    request.session["meta_state"] = state
    redirect = f"{_base(request)}/callback/{kind}"
    if kind == "facebook":
        if not metaapp.facebook_ready():
            raise HTTPException(status_code=503, detail="Facebook Login is not configured yet")
        return RedirectResponse(metaapp.facebook_login_url(redirect, state), status_code=303)
    if not metaapp.threads_ready():
        raise HTTPException(status_code=503, detail="Threads Login is not configured yet")
    return RedirectResponse(metaapp.threads_login_url(redirect, state), status_code=303)


@router.get("/callback/{kind}", dependencies=[Depends(_host_only)])
def callback(kind: str, request: Request, code: str = "", state: str = "", error_description: str = "",
             db: Session = Depends(get_db)):
    if kind not in ("facebook", "threads"):
        raise HTTPException(status_code=404, detail="not found")
    expected = request.session.pop("meta_state", None)
    if not code or not expected or not secrets.compare_digest(state, expected):
        request.session["meta_result"] = {"ok": False, "text": error_description or "Login was cancelled or expired."}
        return RedirectResponse("/", status_code=303)
    redirect = f"{_base(request)}/callback/{kind}"
    try:
        conn = (metaapp.facebook_callback if kind == "facebook" else metaapp.threads_callback)(db, code, redirect)
    except (metaapp.marketing.MetaError, KeyError) as e:
        request.session["meta_result"] = {"ok": False, "text": f"Login failed: {e}"[:300]}
        return RedirectResponse("/", status_code=303)
    ids = dict(request.session.get("meta_conn", {}))
    ids[kind] = conn.id
    request.session["meta_conn"] = ids
    request.session["meta_result"] = {"ok": True, "text": f"Connected: {conn.name}"}
    return RedirectResponse("/", status_code=303)


@router.post("/card", dependencies=[Depends(_host_only), Depends(csrf_guard)])
def card(request: Request, title: str = Form(""), text: str = Form("")):
    if not title.strip():
        request.session["meta_result"] = {"ok": False, "text": "Please enter a title for the image."}
    else:
        request.session["meta_card"] = {"name": metaapp.make_card(title, text), "title": title[:120], "text": text[:300]}
    return RedirectResponse("/#compose", status_code=303)


@router.post("/publish", dependencies=[Depends(_host_only), Depends(csrf_guard)])
def publish(request: Request, target: str = Form(""), message: str = Form(""), with_image: str = Form(""),
            db: Session = Depends(get_db)):
    fb, th = _conns(request, db)
    card = request.session.get("meta_card")
    image = f"{_base(request)}/media/meta/{card['name']}.jpg" if (with_image and card) else None
    if not message.strip() and not image:
        request.session["meta_result"] = {"ok": False, "text": "Write a message or attach the image."}
        return RedirectResponse("/#compose", status_code=303)
    res = metaapp.publish(fb, th, target, message.strip()[:2200], image)
    request.session["meta_result"] = ({"ok": True, "text": f"Published. Post ID: {res['id']}"} if res["ok"]
                                      else {"ok": False, "text": f"Not published: {res['error']}"})
    return RedirectResponse("/#compose", status_code=303)


@router.post("/disconnect", dependencies=[Depends(_host_only), Depends(csrf_guard)])
def disconnect(request: Request, db: Session = Depends(get_db)):
    """Отключить и удалить всё, что приложение хранит об этом пользователе (токены, список страниц)."""
    fb, th = _conns(request, db)
    for conn in (fb, th):
        if conn is not None:
            metaapp.delete_user(db, conn.external_id)
    request.session.pop("meta_conn", None)
    request.session.pop("meta_card", None)
    request.session["meta_result"] = {"ok": True, "text": "Disconnected. Your tokens and Page list were deleted."}
    return RedirectResponse("/", status_code=303)


@router.get("/privacy", dependencies=[Depends(_host_only)])
def privacy(request: Request):
    return _page(request, "privacy")


@router.get("/terms", dependencies=[Depends(_host_only)])
def terms(request: Request):
    return _page(request, "terms")


@router.get("/impressum", dependencies=[Depends(_host_only)])
def impressum(request: Request):
    """Тот же Impressum, что на soloflorentin.de (один шаблон), в оформлении демо-приложения."""
    return _page(request, "legal", page="impressum")


@router.get("/datenschutz", dependencies=[Depends(_host_only)])
def datenschutz(request: Request):
    return _page(request, "legal", page="datenschutz")


@router.get("/data-deletion", dependencies=[Depends(_host_only)])
def deletion_info(request: Request, code: str = "", db: Session = Depends(get_db)):
    rec = db.get(MetaDeletion, code[:40]) if code else None
    return _page(request, "deletion", code=code[:40], rec=rec)


@router.post("/data-deletion", dependencies=[Depends(_host_only)])
async def deletion_callback(request: Request, db: Session = Depends(get_db)):
    """Data Deletion Request Callback: Meta шлёт signed_request, отвечаем ссылкой на статус и кодом."""
    form = await request.form()
    rec = metaapp.deletion_request(db, str(form.get("signed_request", "")))
    if rec is None:
        return JSONResponse({"error": "invalid signed_request"}, status_code=400)
    return JSONResponse({"url": f"{_base(request)}/data-deletion?code={rec.code}", "confirmation_code": rec.code})


@router.post("/deauthorize", dependencies=[Depends(_host_only)])
async def deauthorize(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    raw = str(form.get("signed_request", ""))
    for secret in {config.META_APP_SECRET, config.THREADS_APP_SECRET} - {""}:
        data = metaapp.parse_signed_request(raw, secret)
        if data and data.get("user_id"):
            metaapp.delete_user(db, str(data["user_id"]))
            return JSONResponse({"ok": True})
    return JSONResponse({"error": "invalid signed_request"}, status_code=400)


# картинки для тестовых постов: Meta забирает их по ссылке (с любого из наших доменов)
media_router = APIRouter(include_in_schema=False)


@media_router.get("/media/meta/{name}.jpg")
def card_image(name: str):
    path = metaapp.card_path(name)
    if path is None:
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="image/jpeg")


def meta_conn_list(db: Session) -> list[MetaConnection]:
    return list(db.scalars(select(MetaConnection).order_by(MetaConnection.updated_at.desc())))
