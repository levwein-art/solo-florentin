import uuid
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Case, User, VoucherHotel, Voucher
from .test_admin import _admin

ROOT="/admin/vouchers"

def setup_order(make_session):
    member=make_session()
    email=f"vc-{uuid.uuid4().hex[:12]}@example.org"
    member.register(email)
    with SessionLocal() as db:
        u=db.scalar(select(User).where(User.email==email))
        c=Case(service_key="ru-consular-visa",user_id=u.id,status="review",answers={
            "purpose":"tourist","last_name_latin":"DEMO","first_name_latin":"TEST",
            "passport_number":"DEMO123","citizenship":"DE","birth_date":"1990-01-02",
            "passport_expiry_date":"2035-02-01","arrival_date":"2030-01-01","departure_date":"2030-01-10"})
        db.add(c)
        db.commit()
        return member,c.id

def test_office(make_session,monkeypatch):
    monkeypatch.delenv("VC_VOUCHER_LIVE",raising=False)
    admin=_admin(make_session)
    client,cid=setup_order(make_session)
    assert client.c.get(ROOT).status_code==404
    page=ROOT+"?cid="+cid
    assert "Размещение" in admin.c.get(page).text
    assert admin.post_form(ROOT+"/hotels",{"city":"Омск","name":"Demo","address":"Тест","cid":cid}).status_code==303
    with SessionLocal() as db:
        hid=db.scalar(select(VoucherHotel.id).where(VoucherHotel.name=="Demo"))
    payload={"cid":cid,"participants":[cid],"hotel_id":hid,"evidence":"TEST"}
    assert admin.post_form(ROOT+"/draft",payload).status_code==303
    assert admin.post_form(ROOT+"/draft",payload).status_code==409
    assert "TEST" in admin.c.get(page).text
    with SessionLocal() as db:
        vid=db.scalar(select(Voucher.id).where(Voucher.hotel_id==hid,Voucher.state=="draft"))
    path=ROOT+"/"+vid
    assert admin.c.get(path+"/pdf").content.startswith(b"%PDF")
    assert client.c.get(path+"/pdf").status_code==404
    assert admin.post_form(path+"/issue",{"confirmed":"true"}).status_code==303
    before=admin.c.get(path+"/pdf").content
    assert admin.post_form(path+"/issue",{"confirmed":"true"}).status_code==303
    assert admin.c.get(path+"/pdf").content==before
    assert client.c.get(f"/cases/{cid}/voucher?pdf=true").status_code==404
    assert admin.post_form(path+"/cancel",{"reason":"test"}).status_code==303
    assert admin.c.get(path+"/pdf").status_code==404
    assert admin.post_form(ROOT+"/draft",payload).status_code==303
    with SessionLocal() as db:
        v=db.scalar(select(Voucher).where(Voucher.hotel_id==hid,Voucher.state=="draft"))
        c=db.get(Case,cid)
        c.answers={**c.answers,"arrival_date":"2030-01-02"}
        db.commit()
        assert admin.post_form(ROOT+"/"+v.id+"/issue",{"confirmed":"true"}).status_code==409

def test_individual_release_and_extension(make_session,monkeypatch):
    from .test_extension import _token
    from app.vouchers import active
    monkeypatch.setenv("VC_VOUCHER_LIVE","1")
    monkeypatch.setenv("VC_VOUCHER_ISSUER","SYNTHETIC TEST")
    admin=_admin(make_session)
    client,cid=setup_order(make_session)
    other,_=setup_order(make_session)
    with SessionLocal() as db:
        h=VoucherHotel(city="Омск",name="Тест",address="Пример")
        db.add(h)
        db.commit()
        payload={"cid":cid,"participants":[cid],"hotel_id":h.id,"evidence":"TEST"}
        assert admin.post_form(ROOT+"/draft",payload).status_code==303
        vid=active(db,cid).id
    assert admin.post_form(ROOT+"/"+vid+"/issue",{"confirmed":"true"}).status_code==303
    link=f"/cases/{cid}/voucher?pdf=true"
    binary=client.c.get(link).content
    assert binary.startswith(b"%PDF")
    assert other.c.get(link).status_code==404
    api=make_session().c
    headers={"Authorization":"Bearer "+_token(admin)}
    path="/api/ext/cases/"+cid
    result=api.get(path,headers=headers).json()
    assert result["values"]["voucher_number"].startswith("VC-")
    doc=path+"/documents/voucher-"+vid
    assert api.get(doc,headers=headers).content==binary
    assert admin.post_form(ROOT+"/"+vid+"/cancel",{"reason":"test"}).status_code==303
    assert api.get(doc,headers=headers).status_code==404
    assert client.c.get(link).status_code==404


def test_group_privacy(make_session,monkeypatch):
    from app.vouchers import active
    monkeypatch.setenv("VC_VOUCHER_LIVE","1")
    monkeypatch.setenv("VC_VOUCHER_ISSUER","SYNTHETIC TEST")
    admin=_admin(make_session)
    client,cid=setup_order(make_session)
    _,foreign=setup_order(make_session)
    with SessionLocal() as db:
        c=db.get(Case,cid)
        c.order_ref="DEMO"
        b=Case(service_key=c.service_key,user_id=c.user_id,order_ref=c.order_ref,status="review",
               answers={**c.answers,"passport_number":"DEMO456"})
        h=VoucherHotel(city="Омск",name="Тест",address="Пример")
        db.add_all([b,h])
        db.commit()
        payload={"cid":cid,"participants":[cid,foreign],"hotel_id":h.id,"evidence":"TEST"}
        assert admin.post_form(ROOT+"/draft",payload).status_code==422
        payload["participants"]=[cid,b.id]
        assert admin.post_form(ROOT+"/draft",payload).status_code==303
        vid=active(db,cid).id
        assert active(db,b.id).id==vid
    assert admin.post_form(ROOT+"/"+vid+"/issue",{"confirmed":"true"}).status_code==303
    assert client.c.get(f"/cases/{cid}/voucher?pdf=true").status_code==404
    assert admin.c.get(ROOT+"/"+vid+"/pdf").status_code==200


def test_voucher_chat(monkeypatch):
    from app import chat
    monkeypatch.setattr(chat.llm,"configured",lambda:False)
    assert "пока не выпущен" in chat.case_reply(None,"Мой ваучер?",[],"ru","not_issued")
    assert "ausgestellt" in chat.case_reply(None,"Voucher?",[],"de","issued")


def test_route_with_two_hotels_and_big_group(make_session,monkeypatch):
    """Маршрут Москва → Ростов и группа из 12 человек (больше листа): PDF на нескольких страницах."""
    from pypdf import PdfReader
    from io import BytesIO
    from app.vouchers import active
    from app.models import VoucherStay
    monkeypatch.delenv("VC_VOUCHER_LIVE",raising=False)
    admin=_admin(make_session)
    _,cid=setup_order(make_session)
    with SessionLocal() as db:
        c=db.get(Case,cid)
        c.order_ref="BIG"+uuid.uuid4().hex[:6]
        others=[Case(service_key=c.service_key,user_id=c.user_id,order_ref=c.order_ref,status="review",
                     answers={**c.answers,"passport_number":f"P{i:04d}"}) for i in range(11)]
        a=VoucherHotel(city="Москва",name="A",address="Тверская 1")
        b=VoucherHotel(city="Ростов-на-Дону",name="B",address="Большая Садовая 2")
        db.add_all([*others,a,b])
        db.commit()
        ids=[cid,*[o.id for o in others]]
        base={"cid":cid,"participants":ids,"hotel_id":[a.id,b.id],"evidence":"TEST"}
        assert admin.post_form(ROOT+"/draft",{**base,"until":["2030-01-11"]}).status_code==422  # после выезда
        assert admin.post_form(ROOT+"/draft",{**base,"until":[]}).status_code==422  # нет даты переезда
        assert admin.post_form(ROOT+"/draft",{**base,"until":["2030-01-05"]}).status_code==303
        vid=active(db,cid).id
        assert [s.date_to for s in db.scalars(select(VoucherStay).where(VoucherStay.voucher_id==vid).order_by(VoucherStay.seq))]==["2030-01-05","2030-01-10"]
    page=admin.c.get(ROOT+"?cid="+cid).text
    assert "Москва · A" in page and "Ростов-на-Дону · B" in page
    assert admin.post_form(ROOT+"/"+vid+"/issue",{"confirmed":"true"}).status_code==303
    pdf=PdfReader(BytesIO(admin.c.get(ROOT+"/"+vid+"/pdf").content))
    text="".join(p.extract_text() for p in pdf.pages)
    assert len(pdf.pages)>=2 and "2030-01-05" in text and "P0010" in text


def test_group_limit(make_session):
    from app.vouchers import snapshot, MAX_PEOPLE
    from fastapi import HTTPException
    import pytest
    with pytest.raises(HTTPException):
        snapshot([None]*(MAX_PEOPLE+1),[VoucherHotel(city="X",name="Y",address="Z",active=True)])


def test_hotels_from_reiseauftrag_need_verification(make_session):
    from app.vouchers import SEED
    admin=_admin(make_session)
    _,cid=setup_order(make_session)
    assert len(SEED)>100 and all(r["address"] and r["city"] for r in SEED)
    assert admin.post_form(ROOT+"/hotels/import",{}).status_code==303
    assert admin.post_form(ROOT+"/hotels/import",{}).status_code==303  # повтор без дублей
    with SessionLocal() as db:
        rows=list(db.scalars(select(VoucherHotel).where(VoucherHotel.name=="Don Kikhot Hotel")))
        assert len(rows)==1 and not rows[0].verified and not rows[0].active and rows[0].uses>0
        hid=rows[0].id
    page=admin.c.get(ROOT+"?cid="+cid).text
    assert "google.com/maps/search" in page and "Проверить (" in page
    # непроверенную гостиницу в ваучер не взять
    payload={"cid":cid,"participants":[cid],"hotel_id":hid,"evidence":"TEST"}
    assert admin.post_form(ROOT+"/draft",payload).status_code==422
    assert admin.post_form(ROOT+f"/hotels/{hid}/verify",{"address":"Ulyanovskaya ul. 58, 344002 Rostov-on-Don"}).status_code==303
    with SessionLocal() as db:
        h=db.get(VoucherHotel,hid)
        assert h.verified and h.active
    assert admin.post_form(ROOT+"/draft",payload).status_code==303
