"""Три языка сайта (DE/EN/RU): язык клиента запоминается в аккаунте, всё клиентское — на нём, панель — на русском."""
import html
import re

from sqlalchemy import select

from app import catalog, chat, mailer, reminders
from app.db import SessionLocal
from app.models import Case, User

from .conftest import PASSWORD, Session
from .test_admin import _tag

CYR = re.compile(r"[А-Яа-яЁё]{3,}")


def _visible(page: str) -> str:
    page = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", "\n", page))


def _user(email: str) -> User:
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.email == email))


def test_language_switch_is_saved_in_account(make_session):
    s = make_session()
    email = f"lang-{_tag()}@example.com"
    s.register(email)
    assert _user(email).lang == "ru"  # клиент тестов открывает сайт с Accept-Language: ru
    s.c.get("/cabinet?lang=en")
    assert _user(email).lang == "en"
    s.c.get("/?lang=de")
    assert _user(email).lang == "de"


def test_login_opens_site_in_account_language(make_session):
    s = make_session()
    email = f"lang-{_tag()}@example.com"
    s.register(email)
    s.c.get("/account?lang=en")
    s.post_form("/logout", {})
    fresh = Session()  # новое устройство, браузер на русском, язык вручную не выбирали
    fresh.post_form("/login", {"email": email, "password": PASSWORD}, token_from="/login")
    page = fresh.c.get("/cabinet").text
    assert '<html lang="en">' in page
    fresh.c.close()


def test_language_picked_before_login_wins(make_session):
    s = make_session()
    email = f"lang-{_tag()}@example.com"
    s.register(email)
    s.post_form("/logout", {})
    s.c.get("/login?lang=de")
    s.post_form("/login", {"email": email, "password": PASSWORD}, token_from="/login")
    assert _user(email).lang == "de"


def test_client_pages_have_no_russian_in_de_and_en(make_session):
    s = make_session()
    s.register(f"lang-{_tag()}@example.com")
    paths = ["/", "/visa", "/consular", "/documents", "/insurance", "/tickets", "/prices", "/cabinet", "/account"]
    paths += [f"/visa/{c['key']}" for c in catalog.COUNTRIES]
    for key in ("ru-evisa", "business-plan", "dev-request"):
        if catalog.get_service(key) is None:
            continue
        paths.append(f"/order/{key}")
        r = s.post_form(f"/order/{key}", {"travelers": "1"}, token_from=f"/order/{key}")
        paths.append(r.headers["location"])
    for lang in ("de", "en"):
        s.c.get(f"/?lang={lang}")
        for p in paths:
            r = s.c.get(p)
            assert r.status_code == 200, p
            hits = CYR.findall(_visible(r.text))
            assert not hits, (lang, p, hits[:5])


def test_staff_panel_stays_russian_and_keeps_staff_lang(make_session):
    from .test_admin import _admin
    admin = _admin(make_session)
    page = admin.c.get("/admin?lang=en").text
    assert '<html lang="ru">' in page and "Дела клиентов" in page


def test_reminders_and_email_follow_account_language():
    with SessionLocal() as db:
        for lang in ("en", "de", "ru"):
            u = User(email=f"rem-{_tag()}@example.com", password_hash="x", full_name="Anna", lang=lang)
            db.add(u)
            db.flush()
            c = Case(user_id=u.id, service_key="ru-evisa", status="collecting", answers={})
            db.add(c)
            db.commit()
            db.refresh(c)
            texts = [d.text for d in reminders.due(c)] + [reminders.next_step(c, lang)]
            joined = " ".join(texts)
            if lang == "ru":
                assert CYR.search(joined)
            else:
                assert not CYR.search(joined), (lang, joined)
            msg = mailer.build(u.email, lang, "Anna", [(texts[-1], "https://example.com")])
            assert msg["Subject"] == mailer.SUBJECT[lang]


def test_fallback_bot_answers_in_english():
    for question in ("I need a visa for Russia, how much does it cost?", "How much does it cost?", "Hello"):
        answer = chat.public_rule_based(question, chat.detect_lang(question))
        assert not CYR.search(answer), answer
        assert not re.search(r"\b(Sie|und|Preis)\b", answer), answer


def test_fallback_case_chat_answers_in_english():
    with SessionLocal() as db:
        u = User(email=f"cc-{_tag()}@example.com", password_hash="x", lang="en")
        db.add(u)
        db.flush()
        c = Case(user_id=u.id, service_key="ru-evisa", status="collecting", answers={})
        db.add(c)
        db.commit()
        db.refresh(c)
        answer = chat.case_reply(c, "What is missing?", [], "en")
        assert answer.startswith("Your case is") and not CYR.search(answer), answer
