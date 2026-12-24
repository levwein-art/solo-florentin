"""Страница «Подключения»: суперадмин вводит и проверяет ключи внешних сервисов (Webex, Telegram, WhatsApp, Stripe, Claude)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from . import integrations
from .db import get_db
from .models import User
from .web import audit, csrf_guard, render, require_admin

router = APIRouter(prefix="/admin/integrations")


def _slug(slug: str) -> str:
    if slug not in integrations.BY_SLUG:
        raise HTTPException(status_code=404, detail="not found")
    return slug


def _result(request: Request, slug: str, ok: bool, text: str) -> None:
    request.session["integration_result"] = {"slug": slug, "ok": ok, "text": text[:200]}


@router.get("")
def page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return render(request, "admin/integrations.html", user=admin, items=integrations.view(db),
                  result=request.session.pop("integration_result", None))


@router.post("/{slug}", dependencies=[Depends(csrf_guard)])
async def save(slug: str, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    slug = _slug(slug)
    form = dict(await request.form())
    try:
        changed = integrations.save(db, slug, form, admin.id)
    except ValueError:
        _result(request, slug, False, "Недопустимое значение")
        return RedirectResponse(f"/admin/integrations#{slug}", status_code=303)
    if changed:  # в журнал только имена полей, не значения
        audit(db, "integration_saved", user_id=admin.id, detail=f"{slug}: {','.join(changed)}")
    _result(request, slug, True, "Сохранено" if changed else "Без изменений")
    return RedirectResponse(f"/admin/integrations#{slug}", status_code=303)


@router.post("/{slug}/check", dependencies=[Depends(csrf_guard)])
def check(slug: str, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    slug = _slug(slug)
    ok, text = integrations.check(slug)
    audit(db, "integration_checked", user_id=admin.id, detail=f"{slug}: {'ok' if ok else 'fail'}")
    _result(request, slug, ok, text)
    return RedirectResponse(f"/admin/integrations#{slug}", status_code=303)


@router.post("/meta/import", dependencies=[Depends(csrf_guard)])
def meta_import(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from . import metaapp
    ok, text = metaapp.import_to_marketing(db, admin.id)
    audit(db, "integration_saved", user_id=admin.id, detail=f"meta: import {'ok' if ok else 'none'}")
    _result(request, "meta", ok, text)
    return RedirectResponse("/admin/integrations#meta", status_code=303)
