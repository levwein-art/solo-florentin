"""Каталог стран, страницы цен, оформление заказа и знания бота о ценах."""
import uuid

import pytest
from sqlalchemy import select

from app import catalog, chat
from app.db import SessionLocal
from app.models import Case
from app.routes_auth import safe_next

from .conftest import PASSWORD, Session


def test_catalog_matches_live_site():
    assert len(catalog.COUNTRIES) == 16
    esta = catalog.get_service("us-esta")
    assert [(o["days"], o["price"]) for o in esta["options"]] == [(3, 79), (1, 89)]
    ru = catalog.get_service("ru-evisa")  # продукт RU-EVISA = подробная услуга ru-evisa, без дубля
    assert ru["options"][0]["price"] == 159 and ru["country"] == "russia"
    assert len(ru["fields"]) > 10
    assert catalog.get_service("ru-consular-visa")["price_on_request"]
    assert catalog.get_service("power-of-attorney")["price"] == 299
    assert catalog.get_service("cit-exit")["price"] == 1405
    assert catalog.min_price(catalog.get_country("australia")) == 29
    for svc in catalog.CATALOG.values():
        assert svc["fields"] and svc["documents"], svc["key"]


def test_option_labels():
    assert catalog.option_label({"days": 1}, "ru") == "1 день"
    assert catalog.option_label({"days": 3}, "ru") == "3 дня"
    assert catalog.option_label({"days": 14}, "ru") == "14 дней"
    assert catalog.option_label({"days": 3, "unit": "workdays"}, "ru") == "3 рабочих дня"
    assert catalog.option_label({"days": 1, "unit": "workdays"}, "de") == "1 Werktag"


@pytest.mark.parametrize("path", ["/visa", "/visa/india", "/visa/russia", "/visa/belarus", "/consular", "/prices"])
@pytest.mark.parametrize("lang", ["ru", "de", "en"])
def test_catalog_pages_render(path, lang):
    s = Session()
    r = s.c.get(f"{path}?lang={lang}")
    assert r.status_code == 200, path
    assert "[[" not in r.text


def test_unknown_country_404():
    assert Session().c.get("/visa/atlantis").status_code == 404
    assert Session().c.get("/order/nope").status_code == 404


def test_order_flow_anonymous_to_cases(make_session):
    s = make_session()
    r = s.c.get("/order/us-esta?option=express")
    assert r.status_code == 303 and r.headers["location"].startswith("/register?next=/order/us-esta")
    email = f"order-{uuid.uuid4().hex[:8]}@example.com"
    r = s.post_form("/register", {"email": email, "password": PASSWORD, "full_name": "T", "consent": "1",
                                  "next": "/order/us-esta?option=express"}, token_from="/register")
    assert r.headers["location"] == "/order/us-esta?option=express"
    page = s.c.get("/order/us-esta?option=express")
    assert page.status_code == 200 and "89 €" in page.text
    r = s.post_form("/order/us-esta", {"option": "express", "travelers": "2"}, token_from="/order/us-esta")
    assert r.status_code == 303
    first = r.headers["location"].rsplit("/", 1)[-1]
    with SessionLocal() as db:
        ref = db.get(Case, first).order_ref
        cases = list(db.scalars(select(Case).where(Case.order_ref == ref)))
    assert len(cases) == 2
    assert {(c.service_key, c.option_key, c.price_eur) for c in cases} == {("us-esta", "express", 89)}
    page = s.c.get(f"/cases/{first}")
    assert "89 €" in page.text and ref in page.text


def test_order_on_request_has_no_price(make_session):
    s = make_session()
    s.register(f"req-{uuid.uuid4().hex[:8]}@example.com")
    r = s.post_form("/order/ru-consular-visa", {"travelers": "1"}, token_from="/order/ru-consular-visa")
    cid = r.headers["location"].rsplit("/", 1)[-1]
    with SessionLocal() as db:
        c = db.get(Case, cid)
        assert c.price_eur is None and c.service_key == "ru-consular-visa"


def test_order_travelers_clamped_and_bad_option(make_session):
    s = make_session()
    s.register(f"clamp-{uuid.uuid4().hex[:8]}@example.com")
    r = s.post_form("/order/uk-eta", {"option": "hacked", "travelers": "99"}, token_from="/order/uk-eta")
    cid = r.headers["location"].rsplit("/", 1)[-1]
    with SessionLocal() as db:
        ref = db.get(Case, cid).order_ref
        cases = list(db.scalars(select(Case).where(Case.order_ref == ref)))
    assert len(cases) == 6
    assert all(c.option_key == "standard" and c.price_eur == 59 for c in cases)


def test_safe_next_blocks_open_redirect():
    assert safe_next("/order/us-esta?option=express") == "/order/us-esta?option=express"
    for bad in ("//evil.com", "https://evil.com", "/\\evil.com", "", None):
        assert safe_next(bad) is None


def test_bot_knows_prices_without_llm():
    r = chat.public_rule_based("Сколько стоит виза в Индию?", "ru")
    assert "99 €" in r and "/visa/india" in r
    r = chat.public_rule_based("Was kostet ESTA für die USA?", "de")
    assert "79 €" in r
    r = chat.public_rule_based("Нужна доверенность для России", "ru")
    assert "299 €" in r and "доверенность" in r.lower()
    r = chat.public_rule_based("Brauche eine Apostille", "de")
    assert "249 €" in r
    # короткие сокращения не срабатывают внутри слов
    assert chat.find_country("Ich plane für die Zukunft") is None
    assert chat.find_country("летим в UK в мае")["key"] == "uk"


def test_english_catalog_has_titles(make_session):
    """Английская версия не должна терять названия: раньше на /consular были видны только цены."""
    c = make_session().c
    r = c.get("/consular?lang=en")
    assert "Apostille for Russian documents" in r.text and "Certified translation" in r.text
    assert "30-day e-tourist visa" in c.get("/visa/india").text
    assert "Egypt" in c.get("/prices").text
    assert "Apostille für russische" in c.get("/consular?lang=de").text


def test_ru_consular_asks_for_family():
    """Анкета visa.kdmid.ru: родители, супруг(а) с датой рождения и дети, супруг и дети только по условию."""
    svc = catalog.get_service("ru-consular-visa")
    keys = [f["key"] for f in svc["fields"]]
    for k in ("father_name", "mother_name", "father_birth_date", "mother_birth_date",
              "spouse_name", "spouse_birth_date", "has_children", "children_details"):
        assert k in keys, k
    assert keys.index("marital_status") < keys.index("spouse_birth_date")
    single = {"marital_status": "single", "has_children": "no"}
    _, errors = catalog.validate_answers(svc, single, "ru")
    assert "spouse_birth_date" not in errors and "children_details" not in errors
    assert "father_name" not in errors and "father_birth_date" not in errors  # родители необязательны для граждан ФРГ
    married = {"marital_status": "married", "has_children": "yes", "spouse_birth_date": "1980-13-01"}
    _, errors = catalog.validate_answers(svc, married, "ru")
    assert errors["spouse_birth_date"] == "bad_date"
    assert errors["children_details"] == "required"
    # электронная виза эти вопросы не задаёт
    assert "father_name" not in [f["key"] for f in catalog.get_service("ru-evisa")["fields"]]


def test_entry_rules_have_source_and_are_shown(make_session):
    from app import catalog
    # всё, что обещаем клиенту, имеет источник и дату проверки
    for c in catalog.COUNTRIES:
        for p in c["products"]:
            svc = catalog.get_service(p["key"])
            if svc["facts"] or svc["notice"]:
                assert svc["source"].startswith("https://") and svc["checked"]
    ru = catalog.get_service("ru-evisa")
    assert any("86" in f["ru"] for f in ru["facts"])
    assert "30 дней" in ru["summary"]["ru"] and "16" not in ru["summary"]["ru"]
    by = catalog.get_country("belarus")
    assert "31.12.2027" in by["notice"]["ru"] and "Росси" in by["notice"]["ru"]
    assert catalog.get_service("cn-visa")["price_on_request"]
    assert catalog.get_country("kazakhstan")
    s = make_session()
    assert "31.12.2028" in s.c.get("/visa/china").text
    assert "visaonline.kdmid.ru" in s.c.get("/visa/russia").text
    assert "31.12.2027" in catalog.catalog_digest("ru")


def test_rules_without_source_are_rejected(tmp_path, monkeypatch):
    import shutil
    import pytest
    from app import catalog, config
    for f in config.SERVICES_DIR.glob("*.yaml"):
        shutil.copy(f, tmp_path / f.name)
    p = tmp_path / "_visa_catalog.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace('    checked: "2026-12-18"\n    notice: {ru: "Гражданам Германии виза не нужна до 31.12.2027', '    notice: {ru: "Гражданам Германии виза не нужна до 31.12.2027'), encoding="utf-8")
    monkeypatch.setattr(config, "SERVICES_DIR", tmp_path)
    with pytest.raises(ValueError, match="source/checked"):
        catalog.load_catalog()
