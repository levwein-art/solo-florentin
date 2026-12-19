"""Формула цены: токены, мощность, инфраструктура, время сотрудника, запас, маржа после налога, НДС."""
import copy
import uuid

from app import pricing
from app.catalog import CATALOG

from .test_admin import _admin
from .test_documents import SPEC


def test_price_chain_math():
    p = copy.deepcopy(pricing.P)
    p["tokens"].update(usd_per_mtok_input=4, usd_per_mtok_cache_read=0.2, usd_per_mtok_output=20, cache_share=0.5, usd_to_eur=1)
    p["compute"]["eur_per_ai_hour"] = 1
    p["infra"]["eur_per_order"] = 2
    p["staff"].update(eur_per_hour=50, min_hours=0.5)
    p.update(risk_buffer_pct=10, margin_pct=20, express_pct=50)
    p["tax"].update(income_pct=50, vat_pct=19)
    b = pricing.price({"mtok_in": 2, "mtok_out": 1, "ai_hours": 3, "staff_hours": 2}, p=p)
    assert b["tokens"] == round(2 * (0.5 * 0.2 + 0.5 * 4) + 20, 2) == 24.2
    assert b["cost"] == round(24.2 + 3 + 2 + 100, 2)
    base = b["cost"] * 1.1
    # маржа 20 % после налога 50 % → прибыль до налога 40 % от базы
    assert abs(b["net"] - base * 1.4) < 0.02 and abs(b["profit"] - base * 0.2) < 0.02 and abs(b["income_tax"] - base * 0.2) < 0.02
    assert abs(b["gross"] - b["net"] * 1.19) < 0.02 and b["gross_rounded"] >= b["gross"] and b["gross_rounded"] % 10 == 0
    e = pricing.price({"mtok_in": 2, "mtok_out": 1, "ai_hours": 3, "staff_hours": 2}, express=True, p=p)
    assert abs(e["net"] - b["net"] * 1.5) < 0.02
    # даже без работы человека считается минимум часов контроля
    assert pricing.price({"staff_hours": 0}, p=p)["staff_hours"] == 0.5


def test_round_price():
    assert pricing.round_price(189.1) == 190 and pricing.round_price(1001) == 1050 and pricing.round_price(200) == 200


def test_development_estimate_grows_with_scope():
    small = pricing.estimate_development({"project_type": "website", "must_have": "- a"})
    assert small["factors"][1] == ("features", 3, 3)  # минимум 3 функции
    big = pricing.estimate_development(SPEC | {"must_have": "- a\n- b\n- c\n- d\n- e\n- f", "integrations": "Stripe; WhatsApp, DATEV",
                                               "ui_languages": "немецкий, русский", "design": "needed", "personal_data": "sensitive",
                                               "support": "basic"})
    names = [f[0] for f in big["factors"]]
    assert names == ["project_type", "features", "integrations", "languages", "migration", "design", "sensitive_data"]
    assert big["build"]["gross_rounded"] > small["build"]["gross_rounded"] > 0
    assert big["support_month"]["gross_rounded"] > 0 and "support_month" not in small


def test_admin_sees_pricing_page_and_case_estimate(make_session):
    admin = _admin(make_session)
    html = admin.c.get("/admin/pricing").text
    assert "Формула цены" in html and "Тестовый режим" in html and "claude-opus-5-5" in html
    assert f"{pricing.fixed_price('tech-spec')['gross_rounded']} €" in html
    client = make_session()
    client.register(f"pe-{uuid.uuid4().hex[:8]}@example.com")
    assert client.c.get("/admin/pricing").status_code in (303, 403, 404)
    r = client.post_form("/order/dev-request", {"travelers": "1"}, token_from="/order/dev-request")
    case_id = r.headers["location"].rsplit("/", 1)[-1]
    client.post_form(f"/cases/{case_id}/answers", SPEC | {"request_type": "develop", "has_spec": "no"}, token_from=f"/cases/{case_id}")
    page = admin.c.get(f"/admin/cases/{case_id}").text
    expected = pricing.estimate_development(SPEC)["build"]["gross_rounded"]
    assert "Оценка разработки по формуле" in page and f"{expected} €" in page
    # клиент оценку не видит
    assert "Оценка разработки по формуле" not in client.c.get(f"/cases/{case_id}").text
    assert pricing.applies_to_development(CATALOG["tech-spec"]) and not pricing.applies_to_development(CATALOG["business-plan"])
