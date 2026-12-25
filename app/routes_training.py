"""Раздел «Обучение»: записи работы сотрудников по заказам, разбор по шагам, анализ ИИ и инструкции по услугам."""
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import catalog, config, llm, training
from .db import get_db
from .models import Case, TrainingPlaybook, TrainingRecording, User
from .web import audit, csrf_guard, render, require_admin, require_staff

router = APIRouter(prefix="/admin/training")

ERRORS = {"empty": "Файл пустой.", "too_large": f"Файл больше {config.TRAINING_MAX_MB} МБ. Запишите один заказ.",
          "bad_file": "Это не архив записи.", "no_mht": "В архиве нет файла записи (.mht).",
          "no_steps": "В файле не нашлось шагов записи. Нужен .zip из «Записи действий» Windows."}


def _services() -> dict[str, str]:
    out = {}
    for key, svc in catalog.CATALOG.items():
        title = svc.get("title")
        out[key] = (title.get("ru") or title.get("de") or key) if isinstance(title, dict) else (title or key)
    return out


def _say(request: Request, text: str, ok: bool = True) -> None:
    request.session["training_result"] = {"ok": ok, "text": text}


def _rec(db: Session, rec_id: str) -> TrainingRecording:
    rec = db.get(TrainingRecording, rec_id)
    if rec is None:
        raise HTTPException(404)
    return rec


@router.get("")
def index(request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    recs = list(db.scalars(select(TrainingRecording).order_by(TrainingRecording.created_at.desc()).limit(200)))
    playbooks = {p.service_key: p for p in db.scalars(select(TrainingPlaybook))}
    by_service: dict[str, int] = {}
    for r in recs:
        if r.service_key and r.analysis:
            by_service[r.service_key] = by_service.get(r.service_key, 0) + 1
    return render(request, "admin/training.html", user=staff, recs=recs, playbooks=playbooks, by_service=by_service,
                  services=_services(), ai=llm.configured(), keep_days=config.TRAINING_KEEP_DAYS,
                  max_mb=config.TRAINING_MAX_MB, result=request.session.pop("training_result", None))


@router.post("", dependencies=[Depends(csrf_guard)])
def upload(request: Request, background: BackgroundTasks, file: UploadFile = File(...), title: str = Form(""), service_key: str = Form(""),
           case_ref: str = Form(""), staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    service_key = service_key if service_key in catalog.CATALOG else ""
    case_id = None
    ref = case_ref.strip()[:40]
    if ref:
        case = db.scalar(select(Case).where(or_(Case.id == ref, Case.order_ref == ref)).limit(1))
        if case is None:
            _say(request, "Дело или заказ с таким номером не найден. Запись не сохранена.", ok=False)
            return RedirectResponse("/admin/training", status_code=303)
        case_id = case.id
        service_key = service_key or case.service_key
    data = file.file.read(config.TRAINING_MAX_MB * 1024 * 1024 + 1)
    try:
        rec = training.save(db, data, title or (file.filename or ""), service_key, case_id, staff.id)
    except training.RecordingError as e:
        _say(request, ERRORS.get(e.code, "Не удалось прочитать запись."), ok=False)
        return RedirectResponse("/admin/training", status_code=303)
    audit(db, "staff_training_uploaded", user_id=staff.id, case_id=case_id, detail=f"{rec.id}:{len(rec.steps)}")
    if llm.configured():
        background.add_task(training.analyze_in_background, rec.id)  # разбор, затем оригинал удаляется
    return RedirectResponse(f"/admin/training/{rec.id}", status_code=303)


@router.get("/{rec_id}")
def detail(rec_id: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    rec = _rec(db, rec_id)
    return render(request, "admin/training_rec.html", user=staff, rec=rec, services=_services(), ai=llm.configured(),
                  programs=training.programs(rec.steps), ai_text=training.steps_text(rec.steps or []), delete_after=training.delete_after(rec),
                  case=db.get(Case, rec.case_id) if rec.case_id else None, result=request.session.pop("training_result", None))


@router.post("/{rec_id}/analyze", dependencies=[Depends(csrf_guard)])
def analyze(rec_id: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    rec = _rec(db, rec_id)
    if not llm.configured():
        _say(request, "ИИ не подключён (ключ Anthropic в «Подключениях»). Шаги сохранены, разбор можно сделать позже.", ok=False)
    elif training.analyze(db, rec):
        audit(db, "staff_training_analyzed", user_id=staff.id, detail=rec.id)
        _say(request, "Разбор готов. Оригинал со снимками экрана удалён.")
    else:
        _say(request, "ИИ не ответил, попробуйте ещё раз.", ok=False)
    return RedirectResponse(f"/admin/training/{rec.id}", status_code=303)


@router.post("/playbook/{service_key}", dependencies=[Depends(csrf_guard)])
def playbook(service_key: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    if service_key not in catalog.CATALOG:
        raise HTTPException(404)
    pb = training.build_playbook(db, service_key)
    if pb:
        audit(db, "staff_training_playbook", user_id=staff.id, detail=service_key)
        _say(request, f"Инструкция собрана из {pb.recordings} записей.")
    else:
        _say(request, "Не получилось: нужен подключённый ИИ и хотя бы одна разобранная запись по услуге.", ok=False)
    return RedirectResponse("/admin/training#playbooks", status_code=303)


@router.get("/{rec_id}/original")
def original(rec_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rec = _rec(db, rec_id)
    data = training.read_original(rec)
    if data is None:
        raise HTTPException(404)
    audit(db, "admin_training_original_downloaded", user_id=admin.id, detail=rec.id)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="aufnahme-{rec.id[:8]}.zip"'})


@router.post("/{rec_id}/delete-original", dependencies=[Depends(csrf_guard)])
def delete_original(rec_id: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    rec = _rec(db, rec_id)
    training.delete_original(db, rec)
    audit(db, "staff_training_original_deleted", user_id=staff.id, detail=rec.id)
    _say(request, "Оригинал со снимками экрана удалён. Шаги и разбор остались.")
    return RedirectResponse(f"/admin/training/{rec.id}", status_code=303)


@router.post("/{rec_id}/delete", dependencies=[Depends(csrf_guard)])
def delete(rec_id: str, request: Request, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    rec = _rec(db, rec_id)
    training.delete_original(db, rec)
    db.delete(rec)
    db.commit()
    audit(db, "staff_training_deleted", user_id=staff.id, detail=rec_id)
    _say(request, "Запись удалена полностью.")
    return RedirectResponse("/admin/training", status_code=303)
