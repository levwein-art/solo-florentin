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
