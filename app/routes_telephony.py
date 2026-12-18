"""IP-телефония: вебхук Webex Calling и страница «Звонки» в панели (перезвонить, отметить)."""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, telephony
from .db import get_db
from .models import PhoneCall, User
from .web import audit, csrf_guard, flash, render, require_staff

router = APIRouter()


@router.post("/webhooks/webex/calls")
async def webex_calls(request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    if not telephony.enabled():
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
def calls_page(request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    recent = list(db.scalars(select(PhoneCall).order_by(PhoneCall.started_at.desc()).limit(100)))
    return render(request, "admin/calls.html", user=staff, callbacks=telephony.open_callbacks(db), recent=recent,
                  enabled=telephony.enabled(), live=config.TELEPHONY_LIVE)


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
