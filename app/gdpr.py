"""Права клиента по DSGVO: выгрузка всех его данных (Art. 15 — доступ, Art. 20 — переносимость)."""
import io
import json
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import files
from .models import AuditLog, Conversation, User


def _dt(d) -> str:
    return d.isoformat() if d else ""


def collect(db: Session, user: User) -> dict:
    cases = []
    for c in user.cases:
        cases.append({
            "id": c.id, "service": c.service_key, "status": c.status, "created_at": _dt(c.created_at),
            "answers": c.answers or {}, "submission": c.submission or {}, "tracking": c.tracking or {},
            "price_eur": c.price_eur, "paid_at": _dt(c.paid_at),
            "documents": [{"id": d.id, "kind": d.kind, "name": d.original_name, "size": d.size,
                           "uploaded_at": _dt(d.created_at), "review": d.review, "ai_note": d.ai_note,
                           "file": f"files/{c.id[:8]}/{d.id[:8]}-{files.clean_name(d.original_name)}"} for d in c.documents],
            "messages": [{"role": m.role, "text": m.content, "at": _dt(m.created_at)} for m in c.messages],
            # внутренние заметки сотрудников о деле — тоже данные о человеке (Art. 15)
            "notes": [{"text": n.body, "to_client": n.to_client, "at": _dt(n.created_at)} for n in c.notes],
        })
    chats = []
    for conv in db.scalars(select(Conversation).where(Conversation.user_id == user.id)):
        chats.append({"channel": conv.channel, "started_at": _dt(conv.created_at),
                      "messages": [{"role": m.role, "text": m.body, "at": _dt(m.created_at)} for m in conv.messages]})
    log = [{"action": a.action, "at": _dt(a.created_at)}
           for a in db.scalars(select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.id))]
    return {
        "account": {"email": user.email, "name": user.full_name, "language": user.lang,
                    "registered_at": _dt(user.created_at), "consent_at": _dt(user.consent_at)},
        "cases": cases, "chats": chats, "activity_log": log,
    }


def export_zip(db: Session, user: User) -> bytes:
    data = collect(db, user)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=2))
        for c in user.cases:
            for d in c.documents:
                try:
                    content = files.read_decrypted(c.id, d.stored_name)
                except (FileNotFoundError, OSError):
                    continue
                z.writestr(f"files/{c.id[:8]}/{d.id[:8]}-{files.clean_name(d.original_name)}", content)
    return buf.getvalue()
