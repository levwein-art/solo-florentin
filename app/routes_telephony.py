"""IP-телефония: вебхук Webex Calling и страница «Звонки» в панели (перезвонить, отметить)."""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, integrations, journey, telephony
from .db import get_db
from .models import PhoneCall, User
from .web import audit, csrf_guard, flash, render, require_admin, require_staff

router = APIRouter()


@router.post("/webhooks/placetel/calls")
async def placetel_calls(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Placetel Notify API: события звонков формой; на IncomingCall можно ответить XML-маршрутом."""
    if config.TELEPHONY_PROVIDER != "placetel":
        raise HTTPException(status_code=404, detail="not found")
    raw = await request.body()
    if not telephony.placetel_verify_signature(raw, request.headers.get("x-placetel-signature")):
        return Response(status_code=401)
    from urllib.parse import parse_qsl
    ev = telephony.placetel_parse(dict(parse_qsl(raw.decode("utf-8", "replace"), keep_blank_values=True)))
    if ev is None:
        return Response(status_code=200)
    call, actions = telephony.record(db, ev)
    db.commit()
    if actions:
        background.add_task(telephony.notify, call, actions)
    xml = telephony.placetel_route(call) if ev.event_type == "received" else ""
    return Response(content=xml, media_type="application/xml") if xml else Response(status_code=200)


@router.post("/webhooks/webex/calls")
async def webex_calls(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    if config.TELEPHONY_PROVIDER != "webex":
        raise HTTPException(status_code=404, detail="not found")
    raw = await request.body()
    if not telephony.webex_verify_signature(raw, request.headers.get("x-spark-signature")):
        return Response(status_code=401)
    try:
        ev = telephony.webex_parse(json.loads(raw))
    except ValueError:
        return Response(status_code=400)
    if ev is None:
        return {"ok": True, "ignored": True}
    call, actions = telephony.record(db, ev)
    db.commit()
    if actions:
        background.add_task(telephony.notify, call, actions)
    return {"ok": True}


@router.get("/admin/calls")
def calls_page(request: Request, period: str = "30d", staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    if period not in telephony.PERIODS:
        period = "30d"
    if config.TELEPHONY_PROVIDER == "webex":
        telephony.webex_ensure_token()  # продлевает токен, пока панелью пользуются (refresh token живёт 90 дней)
    journey.relink(db, limit=300)  # клиент мог оставить номер в анкете уже после звонка
    recent = list(db.scalars(select(PhoneCall).order_by(PhoneCall.started_at.desc()).limit(100)))
    ids = {c.user_id for c in recent if c.user_id}
    clients = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return render(request, "admin/calls.html", user=staff, callbacks=telephony.open_callbacks(db), recent=recent, clients=clients,
                  enabled=telephony.enabled(), live=config.TELEPHONY_LIVE, st=telephony.stats(db, period),
                  period=period, periods=telephony.PERIODS, webhook_url=telephony.webhook_url(),
                  has_token=bool(config.WEBEX_ACCESS_TOKEN or config.WEBEX_REFRESH_TOKEN), provider=config.TELEPHONY_PROVIDER,
                  provider_title={"placetel": "Placetel", "webex": "Webex Calling"}.get(config.TELEPHONY_PROVIDER, ""), result=request.session.pop("telephony_result", None))


@router.post("/admin/calls/webhook", dependencies=[Depends(csrf_guard)])
def register_webhook(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Подписаться на события звонков в Webex. Секрет вебхука создаётся, если его ещё нет."""
    telephony.webex_ensure_token()
    if config.WEBEX_ACCESS_TOKEN and not config.WEBEX_WEBHOOK_SECRET:
        integrations.set_value(db, "WEBEX_WEBHOOK_SECRET", integrations.new_secret(), admin.id)
    ok, text = telephony.webex_register_webhook()
    audit(db, "webex_webhook", user_id=admin.id, detail="ok" if ok else "fail")
    request.session["telephony_result"] = {"ok": ok, "text": text}
    return RedirectResponse("/admin/calls", status_code=303)


def _call(db: Session, call_id: str) -> PhoneCall:
    call = db.get(PhoneCall, call_id)
    if call is None:
        raise HTTPException(status_code=404, detail="not found")
    return call


@router.post("/admin/calls/{call_id}/done", dependencies=[Depends(csrf_guard)])
def callback_done(call_id: str, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    call = _call(db, call_id)
    if call.callback_done_at is None:
        call.callback_done_at = datetime.now(timezone.utc)
        call.callback_by = staff.id
        db.commit()
        audit(db, "call_callback_done", user_id=staff.id, detail=call.id)
    return RedirectResponse("/admin/calls", status_code=303)


@router.post("/admin/calls/{call_id}/dial", dependencies=[Depends(csrf_guard)])
def callback_dial(call_id: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    call = _call(db, call_id)
    ok = telephony.dial(call.remote_number)
    audit(db, "call_dial", user_id=staff.id, detail=f"{call.id} {'ok' if ok else 'test'}")
    flash(request, "adm_status_saved" if ok else "adm_tel_test_mode", "ok" if ok else "err")
    return RedirectResponse("/admin/calls", status_code=303)
