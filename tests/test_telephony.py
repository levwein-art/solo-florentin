"""IP-телефония (Webex Calling): вебхук с подписью, пропущенные → «перезвонить», срочные → уведомление сразу."""
import hashlib
import hmac
import json

from app import config, telephony
from app.db import SessionLocal
from app.models import PhoneCall

from .test_admin import _admin

SECRET = "test-webhook-secret"
HOTLINE_PERSON = "person-hotline"


def _ev(call_id, event_type, state, actor="person-office", number="+49 170 1234567", personality="terminator"):
    return {"resource": "telephony_calls", "event": "updated", "actorId": actor,
            "data": {"callId": call_id, "eventType": event_type, "state": state, "personality": personality,
                     "remoteParty": {"name": "Max", "number": number, "privacyEnabled": False},
                     "eventTimestamp": "2026-12-18T10:00:00.000Z"}}


def _post(c, payload, secret=SECRET):
    raw = json.dumps(payload).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha1).hexdigest()
    return c.post("/webhooks/webex/calls", content=raw, headers={"X-Spark-Signature": sig, "Content-Type": "application/json"})


def _on(monkeypatch, sent):
    monkeypatch.setattr(config, "TELEPHONY_PROVIDER", "webex")
    monkeypatch.setattr(config, "WEBEX_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(config, "TELEPHONY_URGENT_LINES", [HOTLINE_PERSON])
    monkeypatch.setattr(telephony.tasks, "send_staff_text", lambda text: sent.append(text) or 1)


def test_off_by_default(make_session):
    assert config.TELEPHONY_PROVIDER == "off" and not config.TELEPHONY_LIVE
    assert _post(make_session().c, _ev("x", "received", "alerting")).status_code == 404


def test_bad_signature_rejected(make_session, monkeypatch):
    _on(monkeypatch, [])
    assert _post(make_session().c, _ev("x1", "received", "alerting"), secret="wrong").status_code == 401


def test_missed_call_becomes_callback(make_session, monkeypatch):
    sent = []
    _on(monkeypatch, sent)
    c = make_session().c
    assert _post(c, _ev("m1", "received", "alerting")).status_code == 200
    assert _post(c, _ev("m1", "disconnected", "disconnected")).status_code == 200
    _post(c, _ev("m1", "disconnected", "disconnected"))  # повтор события не дублирует
    assert len(sent) == 1 and "Пропущенный" in sent[0] and "567" in sent[0] and "1234567" not in sent[0]
    with SessionLocal() as db:
        call = db.query(PhoneCall).filter_by(external_id="m1").one()
        assert call.missed and call.remote_number == "+491701234567" and not call.urgent
    admin = _admin(make_session)
    page = admin.c.get("/admin/calls").text
    assert "Перезвонить (1)" in page and "+491701234567" in page
    # тестовый режим: «набрать» ничего не отправляет
    admin.post_form(f"/admin/calls/{call.id}/dial", {}, token_from="/admin/calls")
    admin.post_form(f"/admin/calls/{call.id}/done", {}, token_from="/admin/calls")
    assert "Перезвонить (0)" in admin.c.get("/admin/calls").text


def test_answered_call_is_not_missed(make_session, monkeypatch):
    sent = []
    _on(monkeypatch, sent)
    c = make_session().c
    for et, st in (("received", "alerting"), ("answered", "connected"), ("disconnected", "disconnected")):
        _post(c, _ev("a1", et, st))
    assert sent == []
    with SessionLocal() as db:
        call = db.query(PhoneCall).filter_by(external_id="a1").one()
        assert not call.missed and call.answered_at and call.ended_at


def test_urgent_line_alerts_immediately(make_session, monkeypatch):
    sent = []
    _on(monkeypatch, sent)
    c = make_session().c
    _post(c, _ev("u1", "received", "alerting", actor=HOTLINE_PERSON))
    _post(c, _ev("u1", "updated", "alerting", actor=HOTLINE_PERSON))
    assert len(sent) == 1 and "Срочный" in sent[0]
    _post(c, _ev("u1", "disconnected", "disconnected", actor=HOTLINE_PERSON))
    assert len(sent) == 2 and "СРОЧНЫЙ" in sent[1]


def test_outgoing_and_ignored_events(make_session, monkeypatch):
    sent = []
    _on(monkeypatch, sent)
    c = make_session().c
    _post(c, _ev("o1", "originated", "connecting", personality="originator"))
    _post(c, _ev("o1", "disconnected", "disconnected", personality="originator"))
    assert sent == []
    assert _post(c, {"resource": "messages", "data": {}}).json()["ignored"]


def test_dial_does_nothing_in_test_mode(monkeypatch):
    called = []
    monkeypatch.setattr(telephony.httpx, "post", lambda *a, **k: called.append(a))
    assert telephony.dial("0170 1234567") is False and called == []
    assert telephony.normalize_number("0049 69 611068") == "+4969611068"


def test_calls_page_stats_and_periods(make_session, monkeypatch):
    sent = []
    _on(monkeypatch, sent)
    c = make_session().c
    with SessionLocal() as db:
        before = telephony.stats(db, "all")
    for et, st in (("received", "alerting"), ("answered", "connected"), ("disconnected", "disconnected")):
        _post(c, _ev("s1", et, st))
    _post(c, _ev("s2", "received", "alerting"))
    _post(c, _ev("s2", "disconnected", "disconnected"))
    with SessionLocal() as db:
        st = telephony.stats(db, "all")
    assert st["incoming"] - before["incoming"] == 2 and st["answered"] - before["answered"] == 1
    assert st["missed"] - before["missed"] == 1
    admin = _admin(make_session)
    for p in ("today", "7d", "30d", "all", "bogus"):
        assert admin.c.get(f"/admin/calls?period={p}").status_code == 200
    page = admin.c.get("/admin/calls?period=all").text
    assert f"Пропущено ({st['missed_share']}%)" in page and "/webhooks/webex/calls" in page


def test_register_webhook_needs_admin_and_token(make_session, monkeypatch):
    from app import integrations
    admin = _admin(make_session)
    monkeypatch.setattr(config, "WEBEX_ACCESS_TOKEN", "")
    admin.post_form("/admin/calls/webhook", {}, token_from="/admin/calls")
    assert "Не задан access token" in admin.c.get("/admin/calls").text
    with SessionLocal() as db:
        integrations.set_value(db, "WEBEX_ACCESS_TOKEN", "tok")
    monkeypatch.setattr(config, "PUBLIC_BASE_URL", "https://example.test")
    posted = []

    class R:
        def __init__(self, code, data):
            self.status_code, self._d = code, data

        def json(self):
            return self._d
    monkeypatch.setattr(telephony.httpx, "get", lambda *a, **k: R(200, {"items": []}))
    monkeypatch.setattr(telephony.httpx, "post", lambda url, **k: posted.append(k["json"]) or R(200, {}))
    admin.post_form("/admin/calls/webhook", {}, token_from="/admin/calls")
    assert posted and posted[0]["resource"] == "telephony_calls" and posted[0]["targetUrl"] == "https://example.test/webhooks/webex/calls"
    assert posted[0]["secret"] and config.WEBEX_WEBHOOK_SECRET == posted[0]["secret"]
    with SessionLocal() as db:
        integrations.save(db, "webex", {"reset_WEBEX_WEBHOOK_SECRET": "1", "reset_WEBEX_ACCESS_TOKEN": "1"}, None)
    assert config.WEBEX_ACCESS_TOKEN == "" and config.WEBEX_WEBHOOK_SECRET == ""


# ---------- Placetel ----------

from urllib.parse import urlencode  # noqa: E402

PT_SECRET = "placetel-secret"


def _pt_on(monkeypatch, sent):
    monkeypatch.setattr(config, "TELEPHONY_PROVIDER", "placetel")
    monkeypatch.setattr(config, "PLACETEL_NOTIFY_SECRET", PT_SECRET)
    monkeypatch.setattr(config, "TELEPHONY_URGENT_LINES", ["+491623555000"])
    monkeypatch.setattr(telephony.tasks, "send_staff_text", lambda text: sent.append(text) or 1)


def _pt(c, secret=PT_SECRET, **form):
    raw = urlencode(form).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return c.post("/webhooks/placetel/calls", content=raw,
                  headers={"X-PLACETEL-SIGNATURE": sig, "Content-Type": "application/x-www-form-urlencoded"})


def test_placetel_signature_and_provider(make_session, monkeypatch):
    c = make_session().c
    assert _pt(c, event="IncomingCall", call_id="p0").status_code == 404  # провайдер не выбран
    _pt_on(monkeypatch, [])
    assert _pt(c, secret="wrong", event="IncomingCall", call_id="p0").status_code == 401
    assert _pt(c, event="Unknown", call_id="p0").status_code == 200


def test_placetel_missed_and_accepted(make_session, monkeypatch):
    sent = []
    _pt_on(monkeypatch, sent)
    c = make_session().c
    _pt(c, event="IncomingCall", call_id="pm1", **{"from": "0170 7654321", "to": "+4969611068"}, direction="in")
    _pt(c, event="HungUp", call_id="pm1", **{"from": "0170 7654321", "to": "+4969611068"}, direction="in",
        type="missed", duration="0")
    assert len(sent) == 1 and "Пропущенный" in sent[0]
    _pt(c, event="IncomingCall", call_id="pa1", **{"from": "anonymous", "to": "+4969611068"}, direction="in")
    _pt(c, event="HungUp", call_id="pa1", **{"from": "anonymous", "to": "+4969611068"}, direction="in",
        type="accepted", duration="125")
    assert len(sent) == 1
    with SessionLocal() as db:
        m = db.query(PhoneCall).filter_by(external_id="pm1").one()
        a = db.query(PhoneCall).filter_by(external_id="pa1").one()
    assert m.missed and m.provider == "placetel" and m.remote_number == "+491707654321" and m.line == "+4969611068"
    assert not a.missed and a.remote_number == "" and round((a.ended_at - a.answered_at).total_seconds()) == 125


def test_placetel_urgent_forward_only_in_live_mode(make_session, monkeypatch):
    sent = []
    _pt_on(monkeypatch, sent)
    c = make_session().c
    r = _pt(c, event="IncomingCall", call_id="pu1", **{"from": "0170 1112223", "to": "0162 3555000"}, direction="in")
    assert r.status_code == 200 and r.content == b"" and len(sent) == 1 and "Срочный" in sent[0]
    monkeypatch.setattr(config, "TELEPHONY_LIVE", True)
    monkeypatch.setattr(config, "TELEPHONY_ESCALATE_TO", "+49170000<1>")
    r = _pt(c, event="IncomingCall", call_id="pu2", **{"from": "0170 1112223", "to": "+491623555000"}, direction="in")
    assert r.headers["content-type"].startswith("application/xml")
    assert b"<Forward>" in r.content and b"+49170000&lt;1&gt;" in r.content


def test_placetel_outgoing_not_missed(make_session, monkeypatch):
    sent = []
    _pt_on(monkeypatch, sent)
    c = make_session().c
    _pt(c, event="OutgoingCall", call_id="po1", **{"from": "+4969611068", "to": "0170 9998887"}, direction="out", peer="777")
    _pt(c, event="HungUp", call_id="po1", **{"from": "+4969611068", "to": "0170 9998887"}, direction="out", type="busy")
    with SessionLocal() as db:
        o = db.query(PhoneCall).filter_by(external_id="po1").one()
    assert o.direction == "out" and o.remote_number == "+491709998887" and not o.missed and sent == []


def test_webex_token_refresh(monkeypatch):
    from app import integrations
    with SessionLocal() as db:
        for k, v in (("WEBEX_CLIENT_ID", "cid"), ("WEBEX_CLIENT_SECRET", "csec"), ("WEBEX_REFRESH_TOKEN", "r1"),
                     ("WEBEX_ACCESS_TOKEN", "old"), ("WEBEX_TOKEN_EXPIRES", "2026-01-01T00:00+00:00")):
            integrations.set_value(db, k, v)
    posted = []

    class R:
        status_code = 200

        def json(self):
            return {"access_token": "new", "refresh_token": "r2", "expires_in": 1209600}
    monkeypatch.setattr(telephony.httpx, "post", lambda url, **k: posted.append((url, k["data"])) or R())
    assert telephony.webex_ensure_token() is True
    assert posted[0][0].endswith("/access_token") and posted[0][1]["grant_type"] == "refresh_token"
    assert config.WEBEX_ACCESS_TOKEN == "new" and config.WEBEX_REFRESH_TOKEN == "r2"
    assert telephony.webex_ensure_token() is False  # свежий токен не трогаем
    with SessionLocal() as db:
        integrations.save(db, "webex", {f"reset_{k}": "1" for k in ("WEBEX_CLIENT_ID", "WEBEX_CLIENT_SECRET",
                          "WEBEX_REFRESH_TOKEN", "WEBEX_ACCESS_TOKEN", "WEBEX_TOKEN_EXPIRES")}, None)
    assert config.WEBEX_ACCESS_TOKEN == ""
