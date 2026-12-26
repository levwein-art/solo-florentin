"""Обучение на работе сотрудников: записи Windows «Запись действий» (psr.exe) по одному заказу.

Сотрудник открыто записывает, как оформляет заказ (Reiseauftrag, браузер, порталы), и загружает .zip в админку.
Оригинал со снимками экрана содержит данные клиентов: он хранится зашифрованным и удаляется сразу после
разбора ИИ, но не позже TRAINING_KEEP_DAYS (7) дней. Для работы из записи берутся только шаги: программа, действие и путь к элементу
(окно → поле). Из них убираются почта, телефоны, номера документов, даты и всё, что набрано на клавиатуре.
ИИ получает только эти очищенные шаги, без снимков экрана.
"""
import email
import email.policy
import io
import logging
import re
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from html import unescape
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, files, llm
from .models import TrainingPlaybook, TrainingRecording

log = logging.getLogger("visumcenter.training")

MAX_STEPS = 400
MAX_UNZIPPED = 300 * 1024 * 1024  # защита от «zip-бомбы»


class RecordingError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---------- чтение файла psr ----------

def _mht_bytes(data: bytes) -> bytes:
    if data[:2] == b"PK":
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise RecordingError("bad_file")
        names = [i for i in zf.infolist() if i.filename.lower().endswith((".mht", ".mhtml"))]
        if not names:
            raise RecordingError("no_mht")
        info = names[0]
        if info.file_size > MAX_UNZIPPED:
            raise RecordingError("too_large")
        return zf.read(info)
    return data


def _html(mht: bytes) -> str:
    msg = email.message_from_bytes(mht, policy=email.policy.default)
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.get_content_type() == "text/html":
            try:
                return part.get_content()
            except Exception:  # noqa: BLE001 — неизвестная кодировка: читаем как есть
                payload = part.get_payload(decode=True) or b""
                return payload.decode("utf-8", "replace")
    text = mht.decode("utf-8", "replace")
    if "<html" in text.lower() or "UserActionData" in text:
        return text
    raise RecordingError("no_steps")


# ---------- очистка от личных данных ----------

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_DATE = re.compile(r"\b\d{1,4}[./-]\d{1,2}[./-]\d{1,4}\b")
_DOC = re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6,12}\b")
_DIGITS = re.compile(r"\d{4,}")
_TYPED = re.compile(r"\[[^\]]*\]")  # psr пишет набранное на клавиатуре в квадратных скобках


def redact(text: str | None) -> str:
    t = unescape(text or "")
    t = _TYPED.sub("[ввод]", t)
    t = _EMAIL.sub("[почта]", t)
    t = _IBAN.sub("[IBAN]", t)
    t = _DATE.sub("[дата]", t)
    t = _DOC.sub("[номер]", t)
    t = _DIGITS.sub("[число]", t)
    return " ".join(t.split())[:300]


# ---------- разбор шагов ----------

_WINDOW_TYPES = {"fenster", "window", "dialog", "окно", "dialogfeld", "titelleiste", "title bar"}
BERLIN = ZoneInfo("Europe/Berlin")


KNOWN_APPS = ("reiseauftrag", "access", "chrome", "edge", "firefox", "internet explorer", "outlook", "word", "excel",
              "acrobat", "explorer", "p-touch", "ups", "elster", "anydesk", "visumcenter", "solo florentin")


def window_title(name: str) -> str:
    """Заголовки окон часто содержат клиента («Auftrag 4711 - Müller - Reiseauftrag», «Kunde: Müller»).
    Простой заголовок без разделителей оставляем. Составной — только известную программу из него, иначе «‹окно›»."""
    name = (name or "").strip()
    if " - " not in name and ":" not in name.replace("://", ""):
        return name
    parts = [p.strip() for p in re.split(r" - |: ", name) if p.strip()]
    known = [p for p in parts if any(a in p.lower() for a in KNOWN_APPS)]
    return known[-1] if known else "‹окно›"


_IN_WINDOW = re.compile(r'\b(in|im|auf|on|в)\s+"([^"]*)"', re.I)


def clean_description(text: str) -> str:
    """Описание шага psr: «... auf "Kunde (Bearbeiten)" in "Auftrag 4711 - Müller" geklickt» → заголовок окна укорачиваем."""
    return redact(_IN_WINDOW.sub(lambda m: f'{m.group(1)} "{window_title(m.group(2))}"', text or ""))


def _level(name: str, ctype: str) -> str:
    if ctype.lower() in _WINDOW_TYPES:
        name = window_title(name)
    name = redact(name)
    return f"{name} ({ctype})" if ctype else name


def _xml_steps(html: str) -> tuple[list[dict], datetime | None]:
    m = re.search(r"<UserActionData.*?</UserActionData>", html, re.S)
    if not m:
        return [], None
    try:
        root = ET.fromstring(m.group(0))
    except ET.ParseError:
        return [], None
    started = None
    session = root.find("RecordSession")
    steps = []
    for a in root.iter("EachAction"):
        levels = [(lv.get("Name") or "", lv.get("ControlType") or "") for lv in a.iter("Level")]
        steps.append({
            "n": int(a.get("ActionNumber") or len(steps) + 1),
            "time": (a.get("Time") or "")[:20],
            "program": redact(a.get("FileDescription") or a.get("FileName") or ""),
            "action": redact(a.findtext("Action") or ""),
            "description": clean_description(a.findtext("Description") or ""),
            "path": " → ".join(_level(n, t) for n, t in levels if n or t)[:400],
            "screenshot": bool((a.findtext("ScreenshotFileName") or "").strip()),
        })
        if len(steps) >= MAX_STEPS:
            break
    if session is not None and session.get("StartTime"):
        try:
            started = datetime.fromisoformat(session.get("StartTime").replace("Z", "+00:00"))
            if started.tzinfo is None:  # psr пишет местное время компьютера офиса
                started = started.replace(tzinfo=BERLIN)
        except ValueError:
            started = None
    return steps, started


_STEP_LINE = re.compile(r"(?:Schritt|Step|Шаг|Krok|Étape)\s+(\d+)\s*:\s*\(([^)]*)\)\s*(.+)")


def _text_steps(html: str) -> list[dict]:
    """Запасной вариант, если в файле нет XML-блока: строки «Schritt 3: (время) описание»."""
    text = unescape(re.sub(r"<[^>]+>", "\n", html))
    steps, seen = [], set()
    for line in text.splitlines():
        m = _STEP_LINE.search(line.strip())
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        desc = m.group(3)
        prog = re.search(r'"([^"]+)"\s*$', desc)
        steps.append({"n": int(m.group(1)), "time": redact(m.group(2).replace("\u200e", ""))[:20], "program": "",
                      "action": "", "description": clean_description(desc), "path": redact(prog.group(1)) if prog else "",
                      "screenshot": True})
        if len(steps) >= MAX_STEPS:
            break
    return steps


def parse(data: bytes) -> tuple[list[dict], datetime | None]:
    html = _html(_mht_bytes(data))
    steps, started = _xml_steps(html)
    if not steps:
        steps = _text_steps(html)
    if not steps:
        raise RecordingError("no_steps")
    steps.sort(key=lambda s: s["n"])
    return steps, started


# ---------- хранение ----------

def _dir():
    d = config.DATA_DIR / "training"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(db: Session, data: bytes, title: str, service_key: str, case_id: str | None, user_id: str) -> TrainingRecording:
    if not data:
        raise RecordingError("empty")
    if len(data) > config.TRAINING_MAX_MB * 1024 * 1024:
        raise RecordingError("too_large")
    steps, started = parse(data)
    stored = uuid.uuid4().hex + ".bin"
    (_dir() / stored).write_bytes(files._fernet().encrypt(data))
    rec = TrainingRecording(title=redact(title)[:200] or "Запись", service_key=service_key, case_id=case_id,
                            uploaded_by=user_id, stored_name=stored, size=len(data), steps=steps, recorded_at=started)
    db.add(rec)
    db.commit()
    return rec


def read_original(rec: TrainingRecording) -> bytes | None:
    if not rec.stored_name or not re.fullmatch(r"[0-9a-f]{32}\.bin", rec.stored_name):
        return None
    path = _dir() / rec.stored_name
    return files._fernet().decrypt(path.read_bytes()) if path.exists() else None


def delete_original(db: Session, rec: TrainingRecording) -> None:
    if rec.stored_name and re.fullmatch(r"[0-9a-f]{32}\.bin", rec.stored_name):
        path = _dir() / rec.stored_name
        if path.exists():
            path.unlink()
    rec.stored_name = None
    rec.original_deleted_at = datetime.now(timezone.utc)
    db.commit()


def delete_after(rec: TrainingRecording) -> datetime:
    created = rec.created_at if rec.created_at.tzinfo else rec.created_at.replace(tzinfo=timezone.utc)
    return created + timedelta(days=config.TRAINING_KEEP_DAYS)


def purge_originals(db: Session, now: datetime | None = None) -> int:
    """Раз в день: удалить оригиналы со снимками экрана старше срока. Очищенные шаги и анализ остаются."""
    now = now or datetime.now(timezone.utc)
    n = 0
    for rec in db.scalars(select(TrainingRecording).where(TrainingRecording.stored_name.is_not(None))):
        if delete_after(rec) <= now:
            delete_original(db, rec)
            n += 1
    return n


# ---------- анализ ИИ ----------

def steps_text(steps: list[dict]) -> str:
    """Для ИИ: программа, действие и путь к элементу. Описания со значениями не передаём."""
    lines = []
    for s in steps:
        bits = [b for b in (s.get("program"), s.get("action"), s.get("path")) if b]
        lines.append(f"{s['n']}. " + " | ".join(bits))
    return "\n".join(lines)[:30000]


ANALYZE_SYSTEM = (
    "Ты аналитик визового центра. Тебе дают шаги, которые сотрудник сделал при оформлении одного заказа: "
    "программа | действие | окно → элемент. Личные данные уже удалены. Напиши по-русски, коротко, Markdown:\n"
    "## Что делали — 2–3 предложения.\n## Порядок действий — нумерованный список крупных шагов с программой.\n"
    "## Поля и данные — какие поля заполнялись и откуда, по-видимому, брались данные (анкета, паспорт, старая программа).\n"
    "## Что можно автоматизировать — что может сделать расширение Chrome или бот, а что остаётся человеку (капча, подпись, оплата).\n"
    "## Вопросы — что неясно из записи. Не выдумывай того, чего нет в шагах."
)

PLAYBOOK_SYSTEM = (
    "Ты аналитик визового центра. Ниже разборы нескольких записей работы сотрудников по одной услуге. "
    "Собери одну рабочую инструкцию по-русски, Markdown: ## Порядок действий (нумерованный), ## Поля и откуда данные "
    "(таблица: программа/портал, поле, источник), ## Что спрашивать у клиента заранее (для чат-бота), "
    "## Что автоматизировать в расширении, ## Где сотрудники делают по-разному. Только то, что есть в разборах."
)


def analyze(db: Session, rec: TrainingRecording) -> bool:
    if not llm.configured():
        return False
    text = llm.complete(ANALYZE_SYSTEM, [{"role": "user", "content": f"Услуга: {rec.service_key or 'не указана'}\n\n{steps_text(rec.steps or [])}"}],
                        max_tokens=1800, timeout=120.0)
    if not text:
        return False
    rec.analysis = text
    rec.analyzed_at = datetime.now(timezone.utc)
    db.commit()
    # Для обучения нужны только формы, поля и порядок действий: снимки экрана с данными клиентов больше не нужны
    delete_original(db, rec)
    return True


def analyze_in_background(rec_id: str) -> None:
    from .db import SessionLocal
    with SessionLocal() as db:
        rec = db.get(TrainingRecording, rec_id)
        if rec is not None and rec.analysis is None:
            analyze(db, rec)


def build_playbook(db: Session, service_key: str) -> TrainingPlaybook | None:
    recs = list(db.scalars(select(TrainingRecording).where(TrainingRecording.service_key == service_key,
                                                          TrainingRecording.analysis.is_not(None))
                           .order_by(TrainingRecording.created_at.desc()).limit(10)))
    if not recs or not llm.configured():
        return None
    joined = "\n\n---\n\n".join(f"Запись {i + 1}:\n{r.analysis}" for i, r in enumerate(recs))
    text = llm.complete(PLAYBOOK_SYSTEM, [{"role": "user", "content": f"Услуга: {service_key}\n\n{joined}"[:60000]}],
                        max_tokens=3000, timeout=180.0)
    if not text:
        return None
    pb = db.get(TrainingPlaybook, service_key) or TrainingPlaybook(service_key=service_key)
    pb.body, pb.recordings = text, len(recs)
    db.add(pb)
    db.commit()
    return pb


def programs(steps: list[dict]) -> list[tuple[str, int]]:
    count: dict[str, int] = {}
    for s in steps or []:
        p = s.get("program") or "—"
        count[p] = count.get(p, 0) + 1
    return sorted(count.items(), key=lambda kv: -kv[1])
