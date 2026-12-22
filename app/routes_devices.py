"""Офисные устройства: сканер паспортов (строка MRZ), наклейки со штрихкодом, ручной сканер штрихкодов.
С портом и принтером работает браузер сотрудника (static/devices.js); сервер только разбирает строку и ищет дело.
Содержимое паспорта не пишется ни в журнал, ни в логи."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import catalog, labels, passport_mrz, tracking
from .db import get_db
from .models import Case, User
from .web import audit, csrf_guard, flash, render, require_staff

router = APIRouter(prefix="/admin")
RAW_MAX = 2000
LOCKED = ("done", "cancelled")


def _case(db: Session, case_id: str) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="not found")
    return case


async def _read(request: Request) -> tuple[dict, dict, list[str]]:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="bad json")
    data, bad = passport_mrz.parse(str(body.get("raw") or "")[:RAW_MAX])
    return body, data, bad


UNREADABLE = JSONResponse({"error": "unreadable"}, status_code=422)


@router.get("/devices")
def devices_page(request: Request, staff: User = Depends(require_staff)):
    code = labels.code_for("0" * 32)
    lines, width = labels.bars(code)
    return render(request, "admin/devices.html", user=staff, code=code, bars=lines, width=width)


@router.post("/passport", dependencies=[Depends(csrf_guard)])
async def passport_lookup(request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    """Паспорт считан вне дела: показать данные и открытые дела с этим номером паспорта (или именем и датой рождения)."""
    try:
        _, data, bad = await _read(request)
    except passport_mrz.MrzError:
        return UNREADABLE
    found = []
    # анкеты зашифрованы, поэтому сравниваем после расшифровки; открытых дел в офисе немного
    for c in db.scalars(select(Case).where(Case.status.not_in(LOCKED)).order_by(Case.updated_at.desc())):
        a = c.answers or {}

        def eq(src):
            v = a.get(passport_mrz.FIELDS[src])
            return bool(v and data.get(src)) and passport_mrz.same(src, v, data[src])
        if eq("passport_number") or (eq("surname") and eq("given_names") and eq("birth_date")):
            svc = catalog.get_service(c.service_key)
            found.append({"url": f"/admin/cases/{c.id}", "id": c.id[:8], "title": catalog.loc(svc["title"], "ru") if svc else c.service_key})
    audit(db, "staff_passport_scanned", user_id=staff.id, detail=f"found={len(found)}")
    return {"data": data, "bad": bad, "cases": found[:20]}


@router.post("/cases/{case_id}/passport", dependencies=[Depends(csrf_guard)])
async def passport_for_case(case_id: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    """Без apply — сравнить паспорт с анкетой. С apply — записать пустые поля и те расхождения, что отметил сотрудник."""
    case = _case(db, case_id)
    svc = catalog.get_service(case.service_key)
    if svc is None:
        raise HTTPException(status_code=404, detail="not found")
    try:
        body, data, bad = await _read(request)
    except passport_mrz.MrzError:
        return UNREADABLE
    rows = passport_mrz.compare(svc, case.answers or {}, data)
    if not body.get("apply"):
        audit(db, "staff_passport_scanned", user_id=staff.id, case_id=case.id)
        labels_by_key = {f["key"]: catalog.loc(f["label"], "ru") for f in svc["fields"]}
        return {"rows": [dict(r, label=catalog.loc(r["label"], "ru")) for r in rows], "locked": case.status in LOCKED,
                "bad": [labels_by_key[k] for b in bad if (k := passport_mrz.FIELDS[b]) in labels_by_key]}
    if case.status in LOCKED:
        return JSONResponse({"error": "locked"}, status_code=409)
    replace = body.get("replace") if isinstance(body.get("replace"), list) else []
    changed = {r["key"]: r["new"] for r in rows if r["state"] == "new" or (r["state"] == "diff" and r["key"] in replace)}
    if changed:
        case.answers = {**(case.answers or {}), **changed}
        db.commit()
        audit(db, "staff_passport_applied", user_id=staff.id, case_id=case.id, detail=",".join(changed))
    flash(request, "adm_passport_saved")
    return {"saved": len(changed)}


@router.get("/cases/{case_id}/label")
def print_label(case_id: str, request: Request, order: str = "", staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    case = _case(db, case_id)
    cases = tracking.order_cases(db, case) if order else [case]
    audit(db, "staff_label_opened", user_id=staff.id, case_id=case.id, detail=str(len(cases)))
    return render(request, "admin/label.html", user=staff, case=case, items=[labels.label(c) for c in cases])


@router.get("/scan/{code}")
def scan(code: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    """Штрихкод с наклейки → дело."""
    prefix = labels.case_prefix(code)
    ids = list(db.scalars(select(Case.id).where(Case.id.like(f"{prefix}%")).limit(2))) if prefix else []
    if len(ids) == 1:
        return RedirectResponse(f"/admin/cases/{ids[0]}", status_code=303)
    if ids:
        return RedirectResponse(f"/admin?status=all&q={prefix}", status_code=303)
    flash(request, "adm_scan_unknown", "err")
    return RedirectResponse("/admin", status_code=303)
