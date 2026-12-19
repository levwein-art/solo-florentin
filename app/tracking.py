"""Путь паспорта по каждому путешественнику: те же четыре отметки, что вела старая программа Reiseauftrag
(паспорт получен, передан в консульство, результат получен, выдан клиенту). Отметки хранятся в Case.tracking:
{"passport_in": "2026-12-18", ..., "result": "issued" | "refused"}. Сотрудник может отметить сразу весь заказ."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import casechat
from .models import Case

MILESTONES = ("passport_in", "at_consulate", "result_in", "handed_out")
RESULTS = ("issued", "refused")

LABELS = {
    "passport_in": {"ru": "Паспорт получен", "de": "Reisepass erhalten", "en": "Passport received"},
    "at_consulate": {"ru": "Передан в консульство", "de": "Beim Konsulat eingereicht", "en": "Submitted to the consulate"},
    "result_in": {"ru": "Паспорт вернулся из консульства", "de": "Reisepass vom Konsulat zurück", "en": "Passport back from the consulate"},
    "handed_out": {"ru": "Выдан клиенту", "de": "An Sie übergeben", "en": "Handed over to you"},
}
RESULT_LABELS = {
    "issued": {"ru": "виза выдана", "de": "Visum erteilt", "en": "visa issued"},
    "refused": {"ru": "в визе отказано", "de": "Visum abgelehnt", "en": "visa refused"},
}


def label(milestone: str, lang: str) -> str:
    return LABELS[milestone].get(lang, LABELS[milestone]["de"])


def result_label(result: str, lang: str) -> str:
    return RESULT_LABELS[result].get(lang, RESULT_LABELS[result]["de"])


def steps(case: Case, lang: str) -> list[dict]:
    tr = case.tracking or {}
    return [{"key": m, "label": label(m, lang), "on": tr.get(m)} for m in MILESTONES]


def order_cases(db: Session, case: Case) -> list[Case]:
    """Все путешественники заказа (тот же order_ref и тот же клиент), без отменённых; без заказа — только это дело."""
    if not case.order_ref:
        return [case]
    rows = db.scalars(select(Case).where(Case.order_ref == case.order_ref, Case.user_id == case.user_id,
                                         Case.status != "cancelled").order_by(Case.created_at, Case.id))
    return list(rows) or [case]


def mark(db: Session, case: Case, milestone: str, on: date | None = None, result: str | None = None) -> bool:
    """Поставить отметку. Вернуть False, если она уже стоит с той же датой и результатом (ничего не меняется)."""
    if milestone not in MILESTONES:
        raise ValueError(milestone)
    if milestone == "result_in" and result not in RESULTS:
        raise ValueError("result")
    tr = dict(case.tracking or {})
    day = (on or date.today()).isoformat()
    if tr.get(milestone) == day and (milestone != "result_in" or tr.get("result") == result):
        return False
    tr[milestone] = day
    if milestone == "result_in":
        tr["result"] = result
    case.tracking = tr  # новый dict, чтобы SQLAlchemy увидел изменение JSON
    lang = casechat.client_lang(case)
    msg = label(milestone, lang)
    if milestone == "result_in":
        msg += f": {result_label(result, lang)}"
    casechat.post(db, case, "system", f"✓ {msg} ({day[8:10]}.{day[5:7]}.{day[:4]})")
    return True


def clear(case: Case, milestone: str) -> None:
    if milestone not in MILESTONES:
        raise ValueError(milestone)
    tr = dict(case.tracking or {})
    tr.pop(milestone, None)
    if milestone == "result_in":
        tr.pop("result", None)
    case.tracking = tr or None
