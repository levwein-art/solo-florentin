"""Отслеживание заказа для клиента и автоматические напоминания.

Что видит клиент: этапы дела («Анкета и документы → Проверка → Подано → Готово») и одну строку «что дальше»
(app/reminders.next_step). Что приходит само: напоминания в чат дела (значок новых сообщений в кабинете)
и, если подключена почта, короткое письмо со ссылкой на дело.

Правила (каждое срабатывает по своему расписанию и не чаще лимита, отметки — в Case.reminders):
  needs_info    сотрудник попросил дополнить, клиент 2 дня молчит (повтор через 3 дня, до 3 раз)
  missing       не хватает документов или полей анкеты, клиент 2 дня ничего не делал (повтор через 3 дня, до 3 раз)
  ready         всё заполнено, но дело не отправлено на проверку (1 день, до 2 раз)
  unpaid        назначена цена, оплаты нет 2 дня (повтор через 3 дня, до 3 раз)
  apply_by      до поездки осталось столько, сколько нужно на оформление + запас 7 дней, а дело ещё не подано
  apply_urgent  до поездки меньше, чем срок оформления + 2 дня: срочно, только экспресс
  passport      паспорт закончится раньше, чем через 6 месяцев после выезда (или уже просрочен)
  appointment   завтра запись на приём (для каждой новой даты приёма отдельно)
  pickup        паспорт вернулся из консульства, но ещё не выдан клиенту (через 2 дня, повтор через 5, до 3 раз)
  trip          поездка через 3 дня, виза выдана: хорошей поездки и страховка
  passport_soon паспорт клиента истекает в ближайшие 6 месяцев (после завершённого дела; только в кабинете, без письма)

Сотрудникам раз в день уходит сводка в Telegram/WhatsApp без имён: сколько дел ждут проверки, ответа,
выдачи паспорта и сколько поездок «горят». Тот же список «горящих» дел есть на главной панели.

Напоминания шлются только в рабочее время (пн–сб, 09–19 по Берлину). Сотрудник может выключить их
для дела. В текстах нет номеров паспортов и других чувствительных данных — только даты и названия документов.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.attributes import set_committed_value

from . import casechat, catalog, config, mailer, payments, submission, tasks
from .brand import BRAND
from .models import AppSetting, Case

log = logging.getLogger("visumcenter.reminders")

TZ = ZoneInfo("Europe/Berlin")
SEND_HOURS = (9, 19)  # с 9:00 до 18:59
FILLING = ("draft", "collecting", "needs_info")
NOT_SUBMITTED = FILLING + ("review",)
APPLY_BUFFER_DAYS = 7
PASSPORT_MONTHS = 6
DIGEST_KEY = "state:reminders_digest_on"


def _months_after(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return date(year, month, 28)


def _d(value) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _fmt(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


T = {
    "missing": {"ru": "Напоминание: чтобы мы начали работу, не хватает: {what}. Добавить можно на странице дела.",
                "de": "Erinnerung: Damit wir starten können, fehlt noch: {what}. Sie können es auf der Seite Ihres Vorgangs ergänzen.",
                "en": "Reminder: before we can start, we still need: {what}. You can add it on your case page."},
    "fields": {"ru": "{n} пол. анкеты", "de": "{n} Angabe(n) im Fragebogen", "en": "{n} questionnaire field(s)"},
    "needs_info": {"ru": "Напоминание: сотрудник просил дополнить данные по делу. Подробности в чате дела.",
                   "de": "Erinnerung: Wir brauchen noch Angaben zu Ihrem Vorgang. Details finden Sie im Chat Ihres Vorgangs.",
                   "en": "Reminder: we still need some information for your case. Details are in your case chat."},
    "ready": {"ru": "Всё заполнено. Нажмите «Отправить на проверку», и мы возьмём дело в работу.",
              "de": "Alles ist ausgefüllt. Klicken Sie auf „Zur Prüfung senden“, dann bearbeiten wir Ihren Vorgang.",
              "en": "Everything is filled in. Click \"Send for review\" and we will start working on your case."},
    "unpaid": {"ru": "Напоминание: заказ ещё не оплачен ({amount} €). Оплатить можно на странице дела.",
               "de": "Erinnerung: Die Bestellung ist noch nicht bezahlt ({amount} €). Sie können auf der Seite Ihres Vorgangs bezahlen.",
               "en": "Reminder: the order is not paid yet ({amount} €). You can pay on your case page."},
    "apply_by": {"ru": "Поездка {trip}. Оформление занимает около {days} дн., поэтому подать нужно до {by}. Пожалуйста, завершите анкету и документы.",
                 "de": "Ihre Reise beginnt am {trip}. Die Bearbeitung dauert etwa {days} Tage, der Antrag sollte bis {by} eingereicht sein. Bitte vervollständigen Sie Fragebogen und Unterlagen.",
                 "en": "Your trip starts on {trip}. Processing takes about {days} days, so we should apply by {by}. Please complete the questionnaire and documents."},
    "apply_urgent": {"ru": "Срочно: до поездки ({trip}) осталось {left} дн., а обычное оформление занимает около {days} дн. Позвоните нам: {phone}, подскажем, успеваем ли и есть ли экспресс.",
                     "de": "Dringend: Bis zur Reise ({trip}) sind es nur noch {left} Tage, die normale Bearbeitung dauert etwa {days} Tage. Rufen Sie uns an: {phone}. Wir sagen Ihnen, ob es noch klappt und ob es Express gibt.",
                     "en": "Urgent: your trip ({trip}) is in {left} days, while normal processing takes about {days} days. Call us: {phone}. We will tell you whether it is still possible and whether express is available."},
    "passport": {"ru": "Проверьте паспорт: он действует до {exp}, а для поездки обычно нужно ещё {months} мес. после выезда (до {need}). Возможно, сначала нужен новый паспорт.",
                 "de": "Bitte prüfen Sie Ihren Reisepass: Er gilt bis {exp}, für die Reise ist meist noch {months} Monate Gültigkeit nach der Ausreise nötig (bis {need}). Eventuell brauchen Sie zuerst einen neuen Pass.",
                 "en": "Please check your passport: it is valid until {exp}, but travel usually requires {months} more months after departure (until {need}). You may need a new passport first."},
    "passport_expired": {"ru": "Паспорт, указанный в анкете, просрочен ({exp}). С ним визу не дадут, нужен действующий паспорт.",
                         "de": "Der im Fragebogen angegebene Reisepass ist abgelaufen ({exp}). Damit wird kein Visum erteilt, Sie brauchen einen gültigen Pass.",
                         "en": "The passport in your questionnaire has expired ({exp}). No visa can be issued with it; you need a valid passport."},
    "appointment": {"ru": "Напоминаем: завтра приём, {when}{place}. Возьмите оригинал паспорта.",
                    "de": "Erinnerung: Morgen ist Ihr Termin, {when}{place}. Bitte bringen Sie Ihren Originalpass mit.",
                    "en": "Reminder: your appointment is tomorrow, {when}{place}. Please bring your original passport."},
    "pickup": {"ru": "Ваш паспорт уже у нас. Заберите его в офисе: {address}, {hours}. Если нужна отправка почтой, напишите здесь.",
               "de": "Ihr Reisepass liegt bei uns. Bitte holen Sie ihn im Büro ab: {address}, {hours}. Wenn wir ihn per Post schicken sollen, schreiben Sie uns hier.",
               "en": "Your passport is with us. Please pick it up at our office: {address}, {hours}. If you want it sent by post, write to us here."},
    "trip": {"ru": "Через {left} дн. поездка. Хорошей дороги! Если ещё нет медицинской страховки, её можно оформить здесь: {url}",
             "de": "In {left} Tagen geht Ihre Reise los. Gute Reise! Falls Sie noch keine Reisekrankenversicherung haben: {url}",
             "en": "Your trip starts in {left} days. Have a good journey! If you have no travel health insurance yet: {url}"},
    "passport_soon": {"ru": "Ваш паспорт действует до {exp}. Для следующих поездок многие страны требуют ещё 6 месяцев срока, его стоит заменить заранее.",
                      "de": "Ihr Reisepass gilt bis {exp}. Viele Länder verlangen 6 Monate Restgültigkeit, ein neuer Pass sollte rechtzeitig beantragt werden.",
                      "en": "Your passport is valid until {exp}. Many countries require 6 months of remaining validity, so it is worth renewing it in time."},
}

STEP_LABELS = {
    "fill": {"ru": "Анкета и документы", "de": "Fragebogen und Unterlagen", "en": "Questionnaire and documents"},
    "review": {"ru": "Проверка", "de": "Prüfung", "en": "Review"},
    "pay": {"ru": "Оплата", "de": "Zahlung", "en": "Payment"},
    "submitted": {"ru": "Подано", "de": "Eingereicht", "en": "Submitted"},
    "work": {"ru": "В работе", "de": "In Bearbeitung", "en": "In progress"},
    "done": {"ru": "Готово", "de": "Fertig", "en": "Done"},
}

NEXT = {
    "fill": {"ru": "Заполните анкету и загрузите документы.", "de": "Bitte füllen Sie den Fragebogen aus und laden Sie die Unterlagen hoch.",
             "en": "Please fill in the questionnaire and upload the documents."},
    "missing": {"ru": "Осталось добавить: {what}.", "de": "Es fehlt noch: {what}.", "en": "Still missing: {what}."},
    "send": {"ru": "Всё готово, нажмите «Отправить на проверку».", "de": "Alles bereit, klicken Sie auf „Zur Prüfung senden“.",
             "en": "All set, click \"Send for review\"."},
    "needs_info": {"ru": "Сотрудник просит дополнить данные, подробности в чате.", "de": "Wir brauchen noch Angaben, Details im Chat.",
                   "en": "We need more information, see the chat."},
    "pay": {"ru": "Оплатите заказ ({amount} €), чтобы мы подали заявку.", "de": "Bitte bezahlen Sie die Bestellung ({amount} €), damit wir den Antrag stellen.",
            "en": "Please pay for the order ({amount} €) so we can apply."},
    "review": {"ru": "Мы проверяем документы. Обычно это занимает один рабочий день.", "de": "Wir prüfen Ihre Unterlagen, meist innerhalb eines Werktags.",
               "en": "We are checking your documents, usually within one working day."},
    "appointment": {"ru": "Приём {when}{place}. Возьмите оригинал паспорта.", "de": "Termin {when}{place}. Bitte Originalpass mitbringen.",
                    "en": "Appointment {when}{place}. Please bring your original passport."},
    "waiting": {"ru": "Заявка подана, ждём решения{eta}.", "de": "Antrag eingereicht, wir warten auf die Entscheidung{eta}.",
                "en": "Application submitted, waiting for the decision{eta}."},
    "eta": {"ru": " примерно к {d}", "de": " etwa bis {d}", "en": " by about {d}"},
    "pickup": {"ru": "Паспорт у нас, заберите его в офисе.", "de": "Ihr Pass liegt bei uns, bitte im Büro abholen.",
               "en": "Your passport is with us, please pick it up at the office."},
    "done": {"ru": "Всё готово.", "de": "Alles erledigt.", "en": "All done."},
    "refused": {"ru": "Консульство отказало в визе. Мы свяжемся с вами и подскажем, что можно сделать.",
                "de": "Das Visum wurde abgelehnt. Wir melden uns und besprechen, was möglich ist.",
                "en": "The visa was refused. We will contact you about the options."},
}


def _t(table: dict, key: str, lang: str, **kw) -> str:
    row = table[key]
    return row.get(lang, row["de"]).format(**kw)


# ---------- что видит клиент: этапы и «что дальше» ----------

def _missing_text(svc: dict, prog: dict, lang: str, limit: int = 4) -> str:
    labels = [casechat.doc_label(svc, k, lang) for k in prog["missing_docs"]]
    parts = labels[:limit]
    if len(labels) > limit:
        parts.append("…")
    if prog["missing_fields"]:
        parts.append(_t(T, "fields", lang, n=len(prog["missing_fields"])))
    return ", ".join(parts)


def _progress(case: Case, svc: dict) -> dict:
    return catalog.progress(svc, case.answers or {}, [d for d in case.documents if d.review != "rejected"])


def _when(appt_at: str) -> str:
    d = _d(appt_at)
    return f"{_fmt(d)} {appt_at[11:16]}".strip() if d else appt_at


def stages(case: Case, lang: str) -> list[dict]:
    """Этапы дела для полосы «где мой заказ»: state = done | current | todo."""
    svc = catalog.get_service(case.service_key) or {}
    visa = submission.applies(svc) if svc else True
    keys = ["fill", "review"]
    if case.price_eur and (payments.enabled() or case.paid_at):
        keys.append("pay")
    keys += ["submitted" if visa else "work", "done"]
    st = case.status
    if st == "cancelled":
        return []
    if st in FILLING:
        current = "fill"
    elif st == "review":
        current = "pay" if "pay" in keys and payments.needs_payment(case) else "review"
    elif st == "submitted":
        current = "submitted" if visa else "work"
    else:  # done
        current = None
    idx = keys.index(current) if current else len(keys)
    out = []
    for i, k in enumerate(keys):
        state = "done" if i < idx else "current" if i == idx else "todo"
        if k == "pay" and case.paid_at:
            state = "done"  # оплатить можно и раньше, ещё при заполнении
        elif k == "pay" and state == "done":
            state = "todo"  # дело ушло дальше без оплаты (цена по запросу, тестовый режим) — оплата всё равно не отмечена
        out.append({"key": k, "label": STEP_LABELS[k].get(lang, STEP_LABELS[k]["de"]), "state": state})
    return out


def next_step(case: Case, lang: str) -> str:
    """Одна строка: что сейчас нужно от клиента или чего мы ждём."""
    svc = catalog.get_service(case.service_key)
    if not svc or case.status == "cancelled":
        return ""
    tr = case.tracking or {}
    sub = case.submission or {}
    if case.status in FILLING:
        if case.status == "needs_info":
            return _t(NEXT, "needs_info", lang)
        prog = _progress(case, svc)
        if prog["complete"]:
            return _t(NEXT, "send", lang)
        if prog["percent"] == 0:
            return _t(NEXT, "fill", lang)
        return _t(NEXT, "missing", lang, what=_missing_text(svc, prog, lang))
    if payments.needs_payment(case):
        return _t(NEXT, "pay", lang, amount=case.price_eur)
    if tr.get("result") == "refused":
        return _t(NEXT, "refused", lang)
    if tr.get("result_in") and not tr.get("handed_out"):
        return _t(NEXT, "pickup", lang)
    if case.status == "review":
        return _t(NEXT, "review", lang)
    if case.status == "submitted":
        appt = sub.get("appt_at") or ""
        appt_day = _d(appt)
        if appt_day and appt_day >= date.today():
            place = f", {sub['appt_place']}" if sub.get("appt_place") else ""
            return _t(NEXT, "appointment", lang, when=_when(appt), place=place)
        eta = _d(sub.get("decision_on"))
        return _t(NEXT, "waiting", lang, eta=_t(NEXT, "eta", lang, d=_fmt(eta)) if eta and eta >= date.today() else "")
    if case.status == "done":
        return _t(NEXT, "done", lang)
    return ""


# ---------- какие напоминания положены делу ----------

@dataclass
class Due:
    key: str  # ключ для отметки (может содержать дату: appointment:2027-01-10)
    text: str
    email: bool = True  # можно ли продублировать письмом


@dataclass(frozen=True)
class Rule:
    first_after: int = 0  # дней тишины до первого напоминания
    repeat: int = 0  # через сколько дней повторить (0 — один раз)
    limit: int = 1


RULES = {
    "missing": Rule(first_after=2, repeat=3, limit=3),
    "needs_info": Rule(first_after=2, repeat=3, limit=3),
    "ready": Rule(first_after=1, repeat=2, limit=2),
    "unpaid": Rule(first_after=2, repeat=3, limit=3),
    "apply_by": Rule(), "apply_urgent": Rule(), "passport": Rule(), "appointment": Rule(),
    "pickup": Rule(first_after=2, repeat=5, limit=3), "trip": Rule(), "passport_soon": Rule(),
}


def lead_days(svc: dict) -> int:
    """Сколько дней занимает оформление (из справочника порталов, app/submission.py)."""
    return submission.guide(svc)["decision_days"]


def _trip(answers: dict) -> tuple[date | None, date | None]:
    return _d(answers.get("arrival_date")), _d(answers.get("departure_date"))


def due(case: Case, today: date | None = None) -> list[Due]:
    """Все напоминания, которые делу положены сегодня по содержанию (без учёта, отправлялись ли они)."""
    today = today or date.today()
    svc = catalog.get_service(case.service_key)
    if not svc or case.status == "cancelled":
        return []
    lang = casechat.client_lang(case)
    a = case.answers or {}
    tr = case.tracking or {}
    sub = case.submission or {}
    idle = (today - _aware(case.updated_at).date()).days if case.updated_at else 0
    out: list[Due] = []
    visa = submission.applies(svc)

    if case.status in FILLING:
        prog = _progress(case, svc)
        if case.status == "needs_info":
            if idle >= RULES["needs_info"].first_after:
                out.append(Due("needs_info", _t(T, "needs_info", lang)))
        elif prog["complete"]:
            if idle >= RULES["ready"].first_after:
                out.append(Due("ready", _t(T, "ready", lang)))
        elif not prog["complete"] and idle >= RULES["missing"].first_after:
            out.append(Due("missing", _t(T, "missing", lang, what=_missing_text(svc, prog, lang))))

    if payments.needs_payment(case) and case.status in ("review", "submitted") and idle >= RULES["unpaid"].first_after:
        out.append(Due("unpaid", _t(T, "unpaid", lang, amount=case.price_eur)))

    arrival, departure = _trip(a)
    if visa and arrival and arrival > today and case.status in NOT_SUBMITTED:
        days = lead_days(svc)
        left = (arrival - today).days
        if left <= days + 2:
            out.append(Due("apply_urgent", _t(T, "apply_urgent", lang, trip=_fmt(arrival), left=left, days=days,
                                              phone=config.OFFICE["express"])))
        elif left <= days + APPLY_BUFFER_DAYS:
            out.append(Due("apply_by", _t(T, "apply_by", lang, trip=_fmt(arrival), days=days,
                                          by=_fmt(arrival - timedelta(days=days + 2)))))

    exp = _d(a.get("passport_expiry_date"))
    if visa and exp and case.status not in ("done",):
        end = departure or arrival
        months = int(svc.get("passport_valid_months", PASSPORT_MONTHS))
        if exp < today:
            out.append(Due("passport", _t(T, "passport_expired", lang, exp=_fmt(exp))))
        elif end and exp < _months_after(end, months):
            out.append(Due("passport", _t(T, "passport", lang, exp=_fmt(exp), months=months,
                                          need=_fmt(_months_after(end, months)))))

    appt = sub.get("appt_at") or ""
    appt_day = _d(appt)
    if appt_day and appt_day == today + timedelta(days=1) and case.status == "submitted":
        place = f", {sub['appt_place']}" if sub.get("appt_place") else ""
        out.append(Due(f"appointment:{appt[:16]}", _t(T, "appointment", lang, when=_when(appt), place=place)))

    back = _d(tr.get("result_in"))
    if back and not tr.get("handed_out") and (today - back).days >= RULES["pickup"].first_after:
        out.append(Due("pickup", _t(T, "pickup", lang, address=config.OFFICE["address"],
                                    hours=config.OFFICE["hours"].get(lang, config.OFFICE["hours"]["de"]))))

    if visa and arrival and case.status == "done" and tr.get("result") != "refused" and 0 < (arrival - today).days <= 3:
        out.append(Due("trip", _t(T, "trip", lang, left=(arrival - today).days, url=f"{config.PUBLIC_BASE_URL}/insurance")))

    if exp and case.status == "done" and today < exp <= _months_after(today, PASSPORT_MONTHS):
        # не реклама по почте: только в кабинете клиента
        out.append(Due(f"passport_soon:{exp.isoformat()}", _t(T, "passport_soon", lang, exp=_fmt(exp)), email=False))
    return out


def _rule(key: str) -> Rule:
    return RULES[key.split(":", 1)[0]]


def should_send(case: Case, d: Due, today: date) -> bool:
    state = case.reminders or {}
    if state.get("off"):
        return False
    rec = (state.get("sent") or {}).get(d.key)
    if not rec:
        return True
    rule = _rule(d.key)
    last = _d(rec.get("on"))
    return bool(rule.repeat and rec.get("n", 1) < rule.limit and last and (today - last).days >= rule.repeat)


def _mark(db: Session, case: Case, key: str, today: date) -> None:
    """Отметить отправку, не трогая updated_at: «сколько дней клиент молчит» и сортировка панели считают по нему."""
    state = dict(case.reminders or {})
    sent = dict(state.get("sent") or {})
    prev = sent.get(key) or {}
    sent[key] = {"on": today.isoformat(), "n": int(prev.get("n", 0)) + 1}
    state["sent"] = sent
    db.execute(update(Case).where(Case.id == case.id).values(reminders=state, updated_at=Case.updated_at)
               .execution_options(synchronize_session=False))
    set_committed_value(case, "reminders", state)


def set_enabled(case: Case, on: bool) -> None:
    state = dict(case.reminders or {})
    if on:
        state.pop("off", None)
    else:
        state["off"] = True
    case.reminders = state or None


def is_enabled(case: Case) -> bool:
    return not (case.reminders or {}).get("off")


def sent_list(case: Case) -> list[dict]:
    """Что уже отправлено по делу (для страницы дела в панели)."""
    sent = (case.reminders or {}).get("sent") or {}
    return sorted(({"key": k, "label": LABELS_RU.get(k.split(":", 1)[0], k), "on": v.get("on", ""), "n": v.get("n", 1)}
                   for k, v in sent.items()), key=lambda r: r["on"], reverse=True)


LABELS_RU = {
    "missing": "Не хватает документов/данных", "needs_info": "Дополнить данные", "ready": "Отправить на проверку", "unpaid": "Оплата",
    "apply_by": "Пора подавать", "apply_urgent": "Срочно: поездка скоро", "passport": "Срок паспорта",
    "appointment": "Завтра приём", "pickup": "Забрать паспорт", "trip": "Скоро поездка", "passport_soon": "Паспорт истекает",
}


# ---------- запуск ----------

def in_send_window(now: datetime | None = None) -> bool:
    local = (now or datetime.now(timezone.utc)).astimezone(TZ)
    return local.weekday() < 6 and SEND_HOURS[0] <= local.hour < SEND_HOURS[1]


@dataclass
class RunResult:
    posted: int = 0
    emails: int = 0
    by_key: dict = field(default_factory=dict)


ACTIVE = ("draft", "collecting", "needs_info", "review", "submitted", "done")


def run(db: Session, now: datetime | None = None, force: bool = False) -> RunResult:
    """Разослать положенные напоминания. Вне рабочего времени ничего не делает (если не force)."""
    now = now or datetime.now(timezone.utc)
    res = RunResult()
    if not force and not in_send_window(now):
        return res
    today = now.astimezone(TZ).date()
    cases = db.scalars(select(Case).options(selectinload(Case.user), selectinload(Case.documents))
                       .where(Case.status.in_(ACTIVE)))
    mail: dict[str, list[tuple[Case, str]]] = {}
    for case in cases:
        if case.status == "done" and case.updated_at and (today - _aware(case.updated_at).date()).days > 400:
            continue
        for d in due(case, today):
            if not should_send(case, d, today):
                continue
            casechat.post(db, case, "system", f"🔔 {d.text}")
            _mark(db, case, d.key, today)
            res.posted += 1
            k = d.key.split(":", 1)[0]
            res.by_key[k] = res.by_key.get(k, 0) + 1
            if d.email and case.user and case.user.email_reminders:
                mail.setdefault(case.user_id, []).append((case, d.text))
    db.commit()
    for items in mail.values():
        user = items[0][0].user
        if mailer.send_reminder(user, items):
            res.emails += 1
    if res.posted:
        log.info("reminders: %s", res.by_key)
    return res


# ---------- для сотрудников ----------

def urgent_trips(db: Session, today: date | None = None) -> list[dict]:
    """Дела, которые ещё не поданы, а поездка уже в пределах срока оформления + запаса."""
    today = today or date.today()
    out = []
    for case in db.scalars(select(Case).options(selectinload(Case.user)).where(Case.status.in_(NOT_SUBMITTED))):
        svc = catalog.get_service(case.service_key)
        if not svc or not submission.applies(svc):
            continue
        arrival, _ = _trip(case.answers or {})
        if not arrival or arrival < today:
            continue
        left, days = (arrival - today).days, lead_days(svc)
        if left <= days + APPLY_BUFFER_DAYS:
            out.append({"case": case, "arrival": arrival, "left": left, "lead": days, "late": left <= days + 2})
    return sorted(out, key=lambda r: r["left"])


def staff_digest(db: Session, today: date | None = None) -> str:
    """Сводка на утро без имён и паспортных данных."""
    today = today or date.today()
    day_ago = datetime.now(timezone.utc) - timedelta(days=1)
    review = [c for c in db.scalars(select(Case).where(Case.status == "review")) if _aware(c.updated_at) < day_ago]
    waiting = [c for c in db.scalars(select(Case).options(selectinload(Case.messages)).where(Case.chat_with_staff.is_(True)))
               if casechat.waiting_for_staff(c)]
    followups = [c for c in db.scalars(select(Case).where(Case.status == "submitted")) if submission.followup_due(c, today)]
    pickup = [c for c in db.scalars(select(Case).where(Case.tracking.is_not(None)))
              if (c.tracking or {}).get("result_in") and not (c.tracking or {}).get("handed_out")]
    trips = urgent_trips(db, today)
    lines = []
    if trips:
        late = sum(1 for t in trips if t["late"])
        lines.append(f"✈️ Поездка скоро, а дело не подано: {len(trips)}" + (f" (горит: {late})" if late else ""))
    if review:
        lines.append(f"📋 Ждут проверки больше суток: {len(review)}")
    if waiting:
        lines.append(f"💬 Клиент ждёт ответа сотрудника: {len(waiting)}")
    if followups:
        lines.append(f"🔎 Пора проверить статус заявки: {len(followups)}")
    if pickup:
        lines.append(f"🛂 Паспорта вернулись, не выданы: {len(pickup)}")
    open_t = tasks.open_tasks(db)
    if open_t:
        lines.append(f"🧩 Открытые задачи на порталах: {len(open_t)}")
    if not lines:
        return ""
    return "\n".join([f"☀️ {BRAND}, {_fmt(today)}"] + lines + [f"{config.PUBLIC_BASE_URL}/admin"])


def send_staff_digest(db: Session, now: datetime | None = None) -> bool:
    """Раз в день после 8:00 по Берлину. Вернуть True, если сводка ушла."""
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(TZ)
    if local.hour < 8 or local.weekday() == 6:
        return False
    today = local.date().isoformat()
    row = db.get(AppSetting, DIGEST_KEY)
    if row is not None and row.value == today:
        return False
    text = staff_digest(db, local.date())
    row = row or AppSetting(key=DIGEST_KEY)
    row.value, row.updated_at = today, now
    db.add(row)
    db.commit()
    if text:
        tasks.send_staff_text(text)
    return bool(text)
