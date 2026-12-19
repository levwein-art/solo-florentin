"""Удаление клиента по DSGVO Art. 17 и что после него остаётся.

Решение владельца (2026-12-19): бухгалтерия и платежи хранятся в Stripe (счёт/квитанция на каждую оплату,
в метаданных платежа — номера дел и ваучеров). При удалении аккаунта с нашего сайта удаляется всё:
аккаунт, анкеты, паспорта, фото, родственники, переписка, PDF ваучеров. Остаётся только техническая
ссылка без имени и адреса: номер платежа Stripe, номер заказа, услуга, сумма, дата и номера ваучеров —
чтобы найти документ в Stripe и не сломать нумерацию ваучеров партнёра. Ссылка заблокирована (Art. 18),
в панели не показывается и удаляется автоматически через 8 лет с конца года оплаты
(§ 147 Abs. 3 AO, § 257 Abs. 4 HGB в редакции BEG IV).
ВАЖНО: перед запуском проверить с юристом/налоговым консультантом.
"""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import catalog, files
from .models import Case, RetainedRecord, Voucher, VoucherMember

YEARS = 8
BASIS = "Zahlungsnachweis in Stripe; § 147 Abs. 1 Nr. 4, Abs. 3 AO; § 257 Abs. 4 HGB (8 Jahre)"


def _aware(d: datetime) -> datetime:
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d


def delete_after(created: datetime) -> datetime:
    """Конец календарного года оплаты + 8 лет."""
    return datetime(created.year + YEARS + 1, 1, 1, tzinfo=timezone.utc)


def _vouchers(db: Session, case: Case) -> list[tuple[VoucherMember, Voucher]]:
    return list(db.execute(select(VoucherMember, Voucher).join(Voucher, Voucher.id == VoucherMember.voucher_id)
                           .where(VoucherMember.case_id == case.id)).all())


def forget_case(db: Session, case: Case) -> RetainedRecord | None:
    """Перед удалением дела: оставить обезличенную ссылку на оплату (если была) и стереть данные из ваучеров."""
    links = _vouchers(db, case)
    numbers = [m.number or v.number for m, v in links if v.state == "issued" and (m.number or v.number)]
    record = None
    if case.paid_at:
        paid = _aware(case.paid_at)
        svc = catalog.get_service(case.service_key)
        record = RetainedRecord(
            kind="payment", reference=case.payment_ref or "",
            data={"stripe": case.payment_ref or "", "order": case.order_ref or case.id[:8],
                  "service": catalog.loc(svc["title"], "de") if svc else case.service_key,
                  "amount_eur": case.price_eur, "date": paid.date().isoformat(), "vouchers": numbers},
            legal_basis=BASIS, delete_after=delete_after(paid))
        db.add(record)
    for member, voucher in links:
        db.delete(member)
        db.flush()
        others = db.scalar(select(VoucherMember).where(VoucherMember.voucher_id == voucher.id).limit(1))
        if others is None:
            # номер ваучера остаётся (нумерация партнёра), имя и маршрут клиента — нет
            voucher.encrypted_pdf = None
            voucher.evidence = files._fernet().encrypt(b"").decode()
    return record


def purge_expired(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    expired = list(db.scalars(select(RetainedRecord).where(RetainedRecord.delete_after <= now)))
    for r in expired:
        db.delete(r)
    db.commit()
    return len(expired)
