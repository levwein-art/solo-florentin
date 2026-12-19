"""Билеты и партнёрские номера: ссылки только из каталога/панели, переход считается, номера вводятся в «Подключения»."""
from sqlalchemy import select

from app import config, insurance, tickets
from app.db import SessionLocal
from app.models import InsuranceClick

from .test_admin import _admin
from .test_integrations import _reset


def test_tickets_page_and_blocks(make_session):
    c = make_session().c
    for lang in ("ru", "de", "en"):
        page = c.get(f"/tickets?lang={lang}").text
        assert "[[" not in page and "/go/ticket/tk-flights?from=page" in page and 'rel="sponsored' in page
    assert "Werbung" in c.get("/tickets?lang=de").text
    assert "/go/ticket/tk-train?from=country" in c.get("/visa/india").text
    assert 'href="/tickets"' in c.get("/").text


def test_go_plain_without_partner_link(make_session):
    _reset()
    c = make_session().c
    r = c.get("/go/ticket/tk-bus?from=page", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://www.flixbus.de/"
    assert c.get("/go/ticket/hm-travel-health", follow_redirects=False).status_code == 404  # каталоги не смешиваются
    assert c.get("/go/ticket/evil", follow_redirects=False).status_code == 404
    with SessionLocal() as db:
        assert db.scalar(select(InsuranceClick).where(InsuranceClick.offer_key == "tk-bus")) is not None


def test_partner_numbers_from_admin_panel(make_session):
    _reset()
    admin = _admin(make_session)
    admin.post_form("/admin/integrations/tickets", {"TICKET_LINK_AVIASALES": "https://avs.io/TESTLINK"},
                    token_from="/admin/integrations")
    assert tickets.target_url(tickets.BY_KEY["tk-flights"]) == "https://avs.io/TESTLINK"
    r = make_session().c.get("/go/ticket/tk-flights", follow_redirects=False)
    assert r.headers["location"] == "https://avs.io/TESTLINK"
    # не https и мусор не сохраняются
    admin.post_form("/admin/integrations/tickets", {"TICKET_LINK_BAHN": "javascript:alert(1)"}, token_from="/admin/integrations")
    assert config.TICKET_LINK_BAHN == ""
    admin.post_form("/admin/integrations/insurance", {"HANSEMERKUR_ADNR": "12ab"}, token_from="/admin/integrations")
    assert config.HANSEMERKUR_ADNR == ""

    admin.post_form("/admin/integrations/insurance", {"HANSEMERKUR_ADNR": "1234567"}, token_from="/admin/integrations")
    url = insurance.target_url(insurance.BY_KEY["hm-travel-health"])
    assert url == "https://secure.hmrv.de/rvw-ba/initBa.jsp?baid=1&adnr=1234567&locale=de_DE&wt=POPUP"
    stats = admin.c.get("/admin/insurance").text
    assert "Aviasales" in stats and "hansemerkur" in stats and "link" in stats
    _reset()
    assert insurance.target_url(insurance.BY_KEY["hm-travel-health"]) == "https://www.hansemerkur.de/reisekrankenversicherung"


def test_bot_digest_mentions_tickets():
    from app.catalog import catalog_digest
    d = catalog_digest("ru")
    assert "/tickets" in d and "do NOT sell or book tickets" in d
