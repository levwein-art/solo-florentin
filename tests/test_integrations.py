"""Подключения из админки: ключи шифруются, не показываются, перекрывают .env, проверка подключения."""
from sqlalchemy import select

from app import config, integrations
from app.db import SessionLocal
from app.models import AppSetting

from .test_admin import _admin


def _reset():
    with SessionLocal() as db:
        for row in db.scalars(select(AppSetting)):
            db.delete(row)
        db.commit()
        integrations.refresh(db)


def test_only_superadmin(make_session):
    from .test_admin import _operator
    op, _uid, _email = _operator(make_session, _admin(make_session))
    assert op.c.get("/admin/integrations").status_code == 404
    assert op.c.get("/admin/calls").status_code == 200  # панель телефонии видна операторам
    assert "Зарегистрировать вебхук" not in op.c.get("/admin/calls").text


def test_save_encrypted_masked_and_reset(make_session):
    _reset()
    admin = _admin(make_session)
    assert admin.c.get("/admin/integrations").status_code == 200
    r = admin.post_form("/admin/integrations/telegram",
                        {"TELEGRAM_BOT_TOKEN": "123456:SECRET-BOT-TOKEN", "STAFF_TELEGRAM_CHAT_IDS": "11, 22"},
                        token_from="/admin/integrations")
    assert r.status_code == 303
    assert config.TELEGRAM_BOT_TOKEN == "123456:SECRET-BOT-TOKEN" and config.STAFF_TELEGRAM_CHAT_IDS == ["11", "22"]
    with SessionLocal() as db:
        row = db.get(AppSetting, "TELEGRAM_BOT_TOKEN")
        assert "SECRET" not in row.value  # в базе зашифровано
    page = admin.c.get("/admin/integrations").text
    assert "SECRET-BOT-TOKEN" not in page and "••••OKEN" in page and "11,22" in page
    # пустой секрет не затирает сохранённый
    admin.post_form("/admin/integrations/telegram", {"TELEGRAM_BOT_TOKEN": "", "STAFF_TELEGRAM_CHAT_IDS": "11,22"},
                    token_from="/admin/integrations")
    assert config.TELEGRAM_BOT_TOKEN == "123456:SECRET-BOT-TOKEN"
    admin.post_form("/admin/integrations/telegram", {"reset_TELEGRAM_BOT_TOKEN": "1", "reset_STAFF_TELEGRAM_CHAT_IDS": "1"},
                    token_from="/admin/integrations")
    assert config.TELEGRAM_BOT_TOKEN == "" and config.STAFF_TELEGRAM_CHAT_IDS == []
    # журнал без значений
    audit = admin.c.get("/admin/audit").text
    assert "SECRET-BOT-TOKEN" not in audit


def test_webex_switch_and_bad_choice(make_session):
    _reset()
    admin = _admin(make_session)
    admin.post_form("/admin/integrations/telephony", {"TELEPHONY_PROVIDER": "webex", "TELEPHONY_URGENT_LINES": "p1,+491623555000"},
                    token_from="/admin/integrations")
    assert config.TELEPHONY_PROVIDER == "webex" and config.TELEPHONY_URGENT_LINES == ["p1", "+491623555000"]
    assert config.TELEPHONY_LIVE is False  # чекбокс не отмечен — тестовый режим
    admin.post_form("/admin/integrations/telephony", {"TELEPHONY_PROVIDER": "hack"}, token_from="/admin/integrations")
    assert config.TELEPHONY_PROVIDER == "webex"
    assert "Недопустимое значение" in admin.c.get("/admin/integrations").text
    assert admin.c.post("/admin/integrations/nope").status_code in (403, 404)
    _reset()
    assert config.TELEPHONY_PROVIDER == "off"


def test_check_buttons(make_session, monkeypatch):
    _reset()
    admin = _admin(make_session)
    admin.post_form("/admin/integrations/stripe/check", {}, token_from="/admin/integrations")
    assert "Не задан secret key" in admin.c.get("/admin/integrations").text

    class R:
        status_code = 200

        def json(self):
            return {"livemode": True}
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_x")
    monkeypatch.setattr(integrations.httpx, "get", lambda *a, **k: R())
    admin.post_form("/admin/integrations/stripe/check", {}, token_from="/admin/integrations")
    assert "РАБОЧИЙ ключ" in admin.c.get("/admin/integrations").text
