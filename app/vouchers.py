"""Staff-controlled tourist vouchers (one or several hotels on the route) with immutable encrypted PDFs."""
import hashlib
import json
import os
from datetime import date
from urllib.parse import quote_plus
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import files
from .db import get_db
from .models import Case, User, Voucher, VoucherHotel, VoucherMember, VoucherStay
from .voucher_pdf import render_pdf
from .web import audit, csrf_guard, get_own_case, render, require_admin, require_staff, require_user

router = APIRouter()
ROOT = "/admin/vouchers"
CANDIDATES = json.loads(Path(__file__).with_name("voucher_candidates.json").read_text("utf-8-sig"))
# 116 гостиниц из маршрутов Reiseauftrag (около 6000 поездок), адреса как их вписывали сотрудники; без персональных данных
SEED = json.loads(Path(__file__).with_name("voucher_seed_hotels.json").read_text("utf-8"))
POST = [Depends(csrf_guard)]
MAX_PEOPLE = 30  # в старой базе Reiseauftrag встречались группы до 27 человек
MAX_STAYS = 5


def eligible(c):
    return c and c.service_key == "ru-consular-visa" and c.answers.get("purpose") == "tourist" and c.status != "cancelled"


def need(ok, message="Проверьте данные", code=422):
    if not ok:
        raise HTTPException(code, message)


def value(s, limit):
    s = s.strip()
    need(s and len(s) <= limit and s.isprintable())
    return s


def active(db, cid):
    return db.scalar(select(Voucher).join(VoucherMember).where(VoucherMember.active_case == cid))


def group(db, c):
    if not c.order_ref:
        return [c]
    return [x for x in db.scalars(select(Case).where(Case.user_id == c.user_id,
            Case.order_ref == c.order_ref).order_by(Case.id)) if eligible(x)]


def snapshot(cases, hotels, splits=()):
    """Данные ваучера. hotels — гостиницы по порядку маршрута, splits — даты переезда между ними (на одну меньше)."""
    need(1 <= len(cases) <= MAX_PEOPLE, f"Выберите от 1 до {MAX_PEOPLE} человек")
    need(1 <= len(hotels) <= MAX_STAYS and len(splits) == len(hotels) - 1, "Проверьте маршрут")
    need(all(h and h.active and h.verified for h in hotels), "Выберите проверенные активные гостиницы")
    people, periods = [], set()
    for c in cases:
        need(eligible(c) and c.user_id == cases[0].user_id and
             (c.id == cases[0].id or (c.order_ref and c.order_ref == cases[0].order_ref)), "Другая группа")
        a = c.answers
        try:
            start,end,born,expiry = [date.fromisoformat(a[k]) for k in
                ("arrival_date","departure_date","birth_date","passport_expiry_date")]
            need(born <= date.today() and born < start < end <= expiry, "Проверьте даты поездки и паспорта")
            periods.add((start,end))
            last,first,nation,passport = [value(a[k],100) for k in
                ("last_name_latin","first_name_latin","citizenship","passport_number")]
        except (ValueError,TypeError,KeyError,AttributeError):
            raise HTTPException(422,"Заполните ФИО, гражданство, паспорт и даты в анкете")
        people.append([last+" "+first,born.isoformat(),nation,passport])
    need(len(periods)==1, "Даты участников не совпадают")
    need(len({(p[2].casefold(),p[3].replace(" ","").upper()) for p in people})==len(people),"Повтор паспорта")
    try:
        cuts = [date.fromisoformat(d) for d in splits]
    except (ValueError, TypeError):
        raise HTTPException(422, "Проверьте даты переездов")
    bounds = [start, *cuts, end]
    need(all(a < b for a, b in zip(bounds, bounds[1:])), "Даты переездов должны идти по порядку внутри поездки")
    stays = [{"city":h.city,"hotel":h.name,"address":h.address,"from":bounds[i].isoformat(),"to":bounds[i+1].isoformat()}
             for i, h in enumerate(hotels)]
    first_stay = stays[0]
    return {"city":first_stay["city"],"hotel":first_stay["hotel"],"address":first_stay["address"],
            "from":start.isoformat(),"to":end.isoformat(),"people":people,
            **({"stays":stays} if len(stays) > 1 else {})}


def route_of(db, v):
    """Гостиницы и даты переездов сохранённого ваучера (старые ваучеры без этапов — одна гостиница)."""
    rows = list(db.scalars(select(VoucherStay).where(VoucherStay.voucher_id == v.id).order_by(VoucherStay.seq)))
    if not rows:
        return [db.get(VoucherHotel, v.hotel_id, with_for_update=True)], []
    return [db.get(VoucherHotel, r.hotel_id, with_for_update=True) for r in rows], [r.date_to for r in rows[:-1]]


def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def members(db, vid):
    return list(db.scalars(select(Case).join(VoucherMember).where(
        VoucherMember.voucher_id==vid).order_by(Case.id).with_for_update()))


def page(cid=""):
    return RedirectResponse(ROOT+("?cid="+cid if cid else ""),303)


@router.get(ROOT)
def office(request:Request,cid:str="",city:str="",staff:User=Depends(require_staff),db:Session=Depends(get_db)):
    c=db.get(Case,cid) if cid else None
    need(not cid or c, "Дело не найдено",404)
    hotels=list(db.scalars(select(VoucherHotel).order_by(VoucherHotel.city,VoucherHotel.name)))
    cities=sorted({h.city for h in hotels if h.active})
    v=active(db,cid) if c else None
    return render(request,"admin/vouchers.html",user=staff,case=c,eligible=eligible(c),voucher=v,
        summary=db.get(VoucherHotel,v.hotel_id) if v else None,
        route=route_of(db,v)[0] if v else [], max_stays=MAX_STAYS,
        reference=files._fernet().decrypt(v.evidence.encode()).decode() if v else "",
        group=group(db,c) if eligible(c) else [],hotels=hotels,cities=cities,city=city,
        candidates=CANDIDATES,maps_link=maps_link,seed_size=len(SEED),registry=db.execute(select(Voucher,VoucherMember.case_id).join(
        VoucherMember).order_by(Voucher.created_at.desc()).limit(100)).all(),
        live=bool(os.getenv("VC_VOUCHER_ISSUER","").strip() and os.getenv("VC_VOUCHER_LIVE")=="1"))


@router.post(ROOT+"/hotels",dependencies=POST)
def hotel_add(city:str=Form(),name:str=Form(),address:str=Form(),cid:str=Form(""),staff:User=Depends(require_staff),db:Session=Depends(get_db)):
    h=VoucherHotel(city=value(city,80),name=value(name,100),address=value(address,160))
    db.add(h)
    db.flush()
    audit(db,"voucher_hotel_added",staff.id,detail=h.id)
    return page(cid if cid and db.get(Case,cid) else "")


def maps_link(h):
    """Ссылка на поиск в Google Maps: сотрудник одним нажатием сверяет название и адрес (без API-ключа)."""
    return "https://www.google.com/maps/search/?api=1&query="+quote_plus(f"{h.name}, {h.address}")


@router.post(ROOT+"/hotels/import",dependencies=POST)
def hotel_import(staff:User=Depends(require_staff),db:Session=Depends(get_db)):
    """Загрузить гостиницы из старой программы как непроверенные и выключенные. Повторный запуск ничего не дублирует."""
    have={(h.city.casefold(),h.name.casefold()) for h in db.scalars(select(VoucherHotel))}
    added=0
    for r in SEED:
        if (r["city"].casefold(),r["name"].casefold()) in have:
            continue
        db.add(VoucherHotel(city=r["city"],name=r["name"],address=r["address"],active=False,verified=False,uses=r["uses"]))
        added+=1
    audit(db,"voucher_hotels_import",staff.id,detail=str(added))
    return page()


@router.post(ROOT+"/hotels/{hid}/verify",dependencies=POST)
def hotel_verify(hid:str,address:str=Form(),staff:User=Depends(require_staff),db:Session=Depends(get_db)):
    h=db.get(VoucherHotel,hid)
    need(h,"Отель не найден",404)
    h.address=value(address,160)
    h.verified=True
    h.active=True
    audit(db,"voucher_hotel_verified",staff.id,detail=hid)
    return page()


@router.post(ROOT+"/hotels/{hid}/toggle",dependencies=POST)
def toggle(hid:str,staff:User=Depends(require_staff),db:Session=Depends(get_db)):
    h=db.get(VoucherHotel,hid)
    need(h,"Отель не найден",404)
    h.active=not h.active
    audit(db,"voucher_hotel_toggle",staff.id,detail=hid)
    return page()


@router.post(ROOT+"/draft",dependencies=POST)
def draft(cid:str=Form(),hotel_id:list[str]=Form(),participants:list[str]=Form(),evidence:str=Form(),
          until:list[str]=Form([]),staff:User=Depends(require_staff),db:Session=Depends(get_db)):
    c=db.get(Case,cid)
    need(eligible(c) and cid in participants)
    selected=[x for x in group(db,c) if x.id in participants]
    need(len(selected)==len(set(participants)),"Проверьте состав группы")
    ids=[h for h in hotel_id if h]
    splits=[d for d in until if d][:max(0,len(ids)-1)]
    hotels=[db.get(VoucherHotel,h) for h in ids]
    data=snapshot(selected,hotels,splits)
    v=Voucher(hotel_id=ids[0],digest=digest(data),
              evidence=files._fernet().encrypt(value(evidence,180).encode()).decode())
    db.add(v)
    db.flush()
    if len(ids) > 1:
        for i,(h,stay) in enumerate(zip(ids,data["stays"])):
            db.add(VoucherStay(voucher_id=v.id,seq=i,hotel_id=h,date_to=stay["to"]))
    for x in selected:
        db.add(VoucherMember(case_id=x.id,active_case=x.id,voucher_id=v.id))
    try:
        audit(db,"voucher_draft",staff.id,cid,v.id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,"У участника уже есть действующий документ или черновик")
    return page(cid)


def current(db,v):
    cases=members(db,v.id)
    hotels,splits=route_of(db,v)
    data=snapshot(cases,hotels,splits)
    need(digest(data)==v.digest,"Данные изменились. Отмените черновик и проверьте основание заново",409)
    return data


def generate(data,number,issuer,demo):
    try:
        return render_pdf(data,number,issuer,demo)
    except ValueError as exc:
        raise HTTPException(422,str(exc))


@router.post(ROOT+"/{vid}/issue",dependencies=POST)
def issue(vid:str,confirmed:bool=Form(False),staff:User=Depends(require_admin),db:Session=Depends(get_db)):
    v=db.get(Voucher,vid,with_for_update=True)
    need(v and confirmed)
    if v.state in ("issued","demo"):
        return page()
    need(v.state=="draft","Документ отменён",409)
    data=current(db,v)
    issuer=os.getenv("VC_VOUCHER_ISSUER","").strip()
    live=bool(issuer and os.getenv("VC_VOUCHER_LIVE")=="1")
    number=("VC-" if live else "DEMO-")+v.id.upper()
    pdf=generate(data,number,issuer or "Visum Center / DEMO",not live)
    result=db.execute(update(Voucher).where(Voucher.id==vid,Voucher.state=="draft").values(
        state="issued" if live else "demo",number=number,encrypted_pdf=files._fernet().encrypt(pdf).decode()))
    need(result.rowcount==1,"Повторите просмотр",409)
    audit(db,"voucher_issue" if live else "voucher_demo",staff.id,detail=vid)
    return page()


@router.post(ROOT+"/{vid}/cancel",dependencies=POST)
def cancel(vid:str,reason:str=Form(),staff:User=Depends(require_staff),db:Session=Depends(get_db)):
    v=db.get(Voucher,vid,with_for_update=True)
    need(v and v.state!="cancelled","Документ недоступен",409)
    need(v.state=="draft" or staff.role=="admin","Требуется администратор",403)
    result=db.execute(update(Voucher).where(Voucher.id==vid,Voucher.state==v.state).values(
        state="cancelled",reason=files._fernet().encrypt(value(reason,200).encode()).decode()))
    need(result.rowcount==1,"Обновите страницу",409)
    db.execute(update(VoucherMember).where(VoucherMember.voucher_id==vid).values(active_case=None))
    audit(db,"voucher_cancelled",staff.id,detail=vid)
    return page()


def download(pdf):
    return Response(pdf,media_type="application/pdf",headers={"Cache-Control":"private, no-store",
        "Content-Disposition":'inline; filename="voucher.pdf"'})


@router.get(ROOT+"/{vid}/pdf")
def staff_pdf(vid:str,staff:User=Depends(require_staff),db:Session=Depends(get_db)):
    v=db.get(Voucher,vid)
    need(v and v.state!="cancelled","Недоступно",404)
    pdf=files._fernet().decrypt(v.encrypted_pdf.encode()) if v.encrypted_pdf else generate(
        current(db,v),"DRAFT","Visum Center / DEMO",True)
    audit(db,"voucher_read",staff.id,detail=vid)
    return download(pdf)


@router.get("/cases/{cid}/voucher")
def client_view(cid:str,request:Request,pdf:bool=False,user:User=Depends(require_user),db:Session=Depends(get_db)):
    c=get_own_case(db,user,cid)
    need(eligible(c),"Недоступно",404)
    v=individual(db,c)
    ready=v is not None
    if pdf:
        need(ready,"Недоступно",404)
        audit(db,"voucher_client_read",user.id,cid,v.id)
        return download(files._fernet().decrypt(v.encrypted_pdf.encode()))
    return render(request,"voucher.html",user=user,case=c,ready=ready)

def individual(db, case):
    """Only share current, individual, released documents outside the staff panel."""
    v=active(db,case.id)
    if not eligible(case) or not v or v.state!="issued":
        return None
    ids=list(db.scalars(select(VoucherMember.case_id).where(VoucherMember.voucher_id==v.id)))
    if ids != [case.id]:
        return None
    try:
        data=snapshot([case],*route_of(db,v))
    except HTTPException:
        return None
    return v if digest(data)==v.digest else None
