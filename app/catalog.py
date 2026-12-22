"""Каталог услуг: каждая услуга — YAML-шаблон дела (поля, документы, шаги).
Новая услуга добавляется файлом в services/, без изменения кода."""
from datetime import date
from pathlib import Path

import yaml

from . import config

LANGS = ("ru", "de", "en")
FIELD_TYPES = {"text", "textarea", "date", "select", "number"}


# Куда летит самолёт на главной (frontend/globe.js) и в каком порядке: [широта, долгота] столицы или главного аэропорта
PLACES = {"india": (28.6, 77.2), "china": (39.9, 116.4), "russia": (55.75, 37.6), "uk": (51.5, -.12), "usa": (40.7, -74.0),
          "egypt": (30.05, 31.25), "thailand": (13.75, 100.5), "kenya": (-1.3, 36.8), "kazakhstan": (51.15, 71.4),
          "saudi-arabia": (24.7, 46.7), "vietnam": (21.0, 105.85), "belarus": (53.9, 27.55), "uzbekistan": (41.3, 69.25),
          "cambodia": (11.55, 104.9), "australia": (-33.85, 151.2), "new-zealand": (-36.85, 174.75)}
STATIC = Path(__file__).parent / "static"


def picture(key: str) -> str:
    """Кадр страны «с орбиты» (tools/brand/make_orbit.js); пусто, если для новой страны его ещё не собрали."""
    return f"/static/orbit/{key}.webp" if (STATIC / "orbit" / f"{key}.webp").is_file() else ""


def loc(value, lang: str):
    """Достать строку нужного языка из {ru:..., de:..., en:...}. Для английского, если перевода нет, — немецкий."""
    if isinstance(value, dict):
        return (value.get(lang) or (value.get("de") if lang == "en" else None) or value.get("de")
                or value.get("ru") or next(iter(value.values()), ""))
    return value


YES_NO = [{"value": "no", "label": {"ru": "Нет", "de": "Nein", "en": "No"}},
          {"value": "yes", "label": {"ru": "Да", "de": "Ja", "en": "Yes"}}]


def active(f: dict, answers: dict) -> bool:
    """Поле с show_if показывается и требуется, только если другое поле имеет одно из значений."""
    cond = f.get("show_if")
    if not cond:
        return True
    return str(answers.get(cond["field"], "") or "") in [str(v) for v in cond["in"]]


def expand_fields(fields: list, forms: dict, path, depth: int = 0) -> list[dict]:
    """Развернуть {use: блок} — общие блоки анкеты из _forms.yaml; choices: yes_no — «Да/Нет»."""
    out: list[dict] = []
    for f in fields:
        if "use" in f:
            if depth > 5 or f["use"] not in forms:
                raise ValueError(f"{path}: нет блока анкеты {f['use']}")
            block = expand_fields(forms[f["use"]]["fields"], forms, path, depth + 1)
            if f.get("section") and block:
                block = [dict(block[0], section=f["section"])] + block[1:]
            out += block
            continue
        f = dict(f)
        if f.get("choices") == "yes_no":
            f["choices"] = YES_NO
        out.append(f)
    return out


def _validate(svc: dict, path) -> None:
    for key in ("key", "title", "summary", "fields", "documents"):
        if key not in svc:
            raise ValueError(f"{path}: нет ключа {key}")
    seen = set()
    for f in svc["fields"]:
        if f["type"] not in FIELD_TYPES:
            raise ValueError(f"{path}: неизвестный тип поля {f['type']}")
        if f["key"] in seen:
            raise ValueError(f"{path}: повтор поля {f['key']}")
        seen.add(f["key"])
        if f["type"] == "select" and not f.get("choices"):
            raise ValueError(f"{path}: у select {f['key']} нет choices")
        if f.get("show_if") and f["show_if"]["field"] not in seen:
            raise ValueError(f"{path}: show_if поля {f['key']} ссылается на {f['show_if']['field']}, которого нет выше")


def _load_yaml(name: str):
    path = config.SERVICES_DIR / name
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None


DEFAULT_STEPS = {
    "eta": [{"ru": "Заполните анкету и загрузите паспорт", "de": "Fragebogen ausfüllen und Pass hochladen", "en": "Fill in the questionnaire and upload your passport"},
            {"ru": "Мы проверяем данные", "de": "Wir prüfen die Daten", "en": "We check the data"},
            {"ru": "Подаём заявление онлайн", "de": "Wir stellen den Antrag online", "en": "We submit the application online"},
            {"ru": "Разрешение приходит вам на почту и в кабинет", "de": "Die Genehmigung kommt per E-Mail und in Ihren Bereich", "en": "The authorisation arrives by email and in your area"}],
    "evisa": [{"ru": "Заполните анкету, загрузите паспорт и фото", "de": "Fragebogen ausfüllen, Pass und Foto hochladen", "en": "Fill in the questionnaire, upload passport and photo"},
              {"ru": "Мы проверяем данные и фото", "de": "Wir prüfen Daten und Foto", "en": "We check the data and photo"},
              {"ru": "Подаём заявление на портале", "de": "Wir stellen den Antrag auf dem Portal", "en": "We submit the application on the portal"},
              {"ru": "Электронная виза приходит вам на почту и в кабинет", "de": "Das E-Visum kommt per E-Mail und in Ihren Bereich", "en": "The e-visa arrives by email and in your area"}],
    "arrival_card": [{"ru": "Заполните данные поездки", "de": "Reisedaten angeben", "en": "Enter your travel details"},
                     {"ru": "Мы оформляем карту прибытия", "de": "Wir erstellen die Einreisekarte", "en": "We create the arrival card"},
                     {"ru": "Подтверждение приходит в кабинет", "de": "Die Bestätigung kommt in Ihren Bereich", "en": "The confirmation arrives in your area"}],
    "consular": [{"ru": "Опишите запрос и загрузите документы", "de": "Anliegen beschreiben und Dokumente hochladen", "en": "Describe your request and upload documents"},
                 {"ru": "Сотрудник уточняет объём, документы и цену", "de": "Wir klären Umfang, Unterlagen und Preis", "en": "We clarify scope, documents and price"},
                 {"ru": "Подача и сопровождение до результата", "de": "Einreichung und Begleitung bis zum Ergebnis", "en": "Submission and support until the result"}],
}


def load_catalog() -> tuple[dict[str, dict], list[dict], list[dict]]:
    """Вернуть (все заказываемые услуги по ключу, страны с продуктами, группы консульских услуг)."""
    catalog: dict[str, dict] = {}
    # общие блоки анкет: _form_blocks.yaml, _forms.yaml и тематические _forms_*.yaml (например, _forms_it.yaml)
    forms: dict = {}
    for path in sorted(config.SERVICES_DIR.glob("_form*.yaml")):
        forms.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    for name, form in forms.items():
        form["fields"] = expand_fields(form.get("fields", []), forms, f"_forms.yaml:{name}")
    for path in sorted(config.SERVICES_DIR.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        svc = yaml.safe_load(path.read_text(encoding="utf-8"))
        svc["fields"] = expand_fields(svc["fields"], forms, path)
        if svc.get("include_form"):
            # общий блок полей (например, цифры финплана) дописывается в конец анкеты
            svc["fields"] = list(svc["fields"]) + list(forms[svc["include_form"]]["fields"])
        _validate(svc, path)
        catalog[svc["key"]] = svc

    def body(src: dict, path: str) -> dict:
        if src.get("service"):
            base = catalog.get(src["service"])
            if base is None:
                raise ValueError(f"{path}: нет услуги {src['service']}")
            return {"fields": base["fields"], "documents": base["documents"], "steps": base.get("steps")}
        form = forms.get(src.get("form", "consular_request"))
        if form is None:
            raise ValueError(f"{path}: нет шаблона анкеты {src.get('form')}")
        return {"fields": form["fields"], "documents": form["documents"], "steps": None}

    countries = (_load_yaml("_visa_catalog.yaml") or {}).get("countries", [])
    for c in countries:
        for src, where in [(c, c["key"])] + [(p, p["code"]) for p in c["products"]]:
            # всё, что мы обещаем клиенту (правила въезда, сроки), должно иметь источник и дату проверки
            if (src.get("facts") or src.get("notice")) and not ((src.get("source") or c.get("source"))
                                                                  and (src.get("checked") or c.get("checked"))):
                raise ValueError(f"_visa_catalog.yaml:{where}: у правил нет source/checked")
        for p in c["products"]:
            # продукт с подробной анкетой (service:) становится этой же услугой, чтобы не было двух копий
            key = p["service"] if p.get("service") else p["code"].lower()
            if key in catalog and not p.get("service"):
                raise ValueError(f"_visa_catalog.yaml: повтор ключа {key}")
            b = body(p, f"_visa_catalog.yaml:{p['code']}")
            entry = {
                "key": key, "code": p["code"], "kind": p["kind"], "country": c["key"],
                "title": {lg: f"{loc(c['name'], lg)}: {loc(p['title'], lg)}" for lg in LANGS},
                "product_title": p["title"], "summary": p.get("details", {}), "details": p.get("details", {}),
                "options": p.get("options", []), "price_on_request": bool(p.get("price_on_request")) or not p.get("options"),
                "facts": p.get("facts", []), "source": p.get("source") or c.get("source"),
                "checked": p.get("checked") or c.get("checked"), "notice": c.get("notice"),
                "fields": b["fields"], "documents": b["documents"],
                "steps": b["steps"] or DEFAULT_STEPS.get(p["kind"], DEFAULT_STEPS["consular"]),
            }
            _validate(entry, f"_visa_catalog.yaml:{p['code']}")
            catalog[key] = entry
            p["key"] = key

    groups = (_load_yaml("_consular.yaml") or {}).get("groups", [])
    for g in groups:
        for it in g["items"]:
            key = it["service"] if it.get("service") else it["code"].lower()
            if key in catalog and not it.get("service"):
                raise ValueError(f"_consular.yaml: повтор ключа {key}")
            b = body({"service": it.get("service")} if it.get("service") else {"form": it.get("form", "consular_request")},
                     f"_consular.yaml:{it['code']}")
            entry = {
                "key": key, "code": it["code"], "kind": "consular", "country": "russia", "group": g["key"],
                "title": it["title"], "summary": g["name"], "price": it.get("price"),
                "options": [{"key": "standard", "price": it["price"]}] if it.get("price") else [],
                "price_on_request": not it.get("price"),
                "fields": b["fields"], "documents": b["documents"],
                "steps": b["steps"] or DEFAULT_STEPS["consular"],
            }
            _validate(entry, f"_consular.yaml:{it['code']}")
            catalog[key] = entry
            it["key"] = key

    # документ-сервис: подробная анкета из services/*.yaml + варианты срока и цены из _documents.yaml
    doc_groups = (_load_yaml("_documents.yaml") or {}).get("groups", [])
    for g in doc_groups:
        for it in g["items"]:
            base = catalog.get(it["service"])
            if base is None:
                raise ValueError(f"_documents.yaml: нет услуги {it['service']}")
            base.update({
                "code": it["code"], "kind": "document", "group": g["key"], "details": it.get("details", {}),
                "options": it.get("options", []), "price_on_request": not it.get("options"),
            })
            it["key"] = base["key"]
            it["title"] = base["title"]
    return catalog, countries, groups, doc_groups


CATALOG, COUNTRIES, CONSULAR_GROUPS, DOCUMENT_GROUPS = load_catalog()
for _c in COUNTRIES:
    # ISO-код из эмодзи флага: эмодзи флагов не рисуются в Windows, поэтому показываем код
    _c["iso"] = "".join(chr(ord(ch) - 0x1F1E6 + ord("A")) for ch in _c.get("flag", "") if 0x1F1E6 <= ord(ch) <= 0x1F1FF)
COUNTRY_BY_KEY = {c["key"]: c for c in COUNTRIES}


def get_country(key: str) -> dict | None:
    return COUNTRY_BY_KEY.get(key)


def get_option(svc: dict, option_key: str | None) -> dict | None:
    for o in svc.get("options", []):
        if o["key"] == option_key:
            return o
    return None


def min_price(country: dict) -> int | None:
    prices = [o["price"] for p in country["products"] for o in p.get("options", []) if o.get("price")]
    return min(prices) if prices else None


def _plural_ru(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def option_label(option: dict, lang: str) -> str:
    """«3 дня» / «1 рабочий день» / «3 Tage» / «1 Werktag»."""
    days = option.get("days")
    if not days:
        return ""
    work = option.get("unit") == "workdays"
    if lang == "de":
        return f"{days} {'Werktag' if days == 1 else 'Werktage'}" if work else f"{days} {'Tag' if days == 1 else 'Tage'}"
    if lang == "en":
        return f"{days} {'working day' if days == 1 else 'working days'}" if work else f"{days} {'day' if days == 1 else 'days'}"
    if work:
        return f"{days} " + _plural_ru(days, "рабочий день", "рабочих дня", "рабочих дней")
    return f"{days} " + _plural_ru(days, "день", "дня", "дней")


def catalog_digest(lang: str) -> str:
    """Короткий текст каталога для бота: страна → продукт → срок и цена."""
    lines = []
    for c in COUNTRIES:
        if c.get("notice"):
            lines.append(f"- {loc(c['name'], lang)} — ВАЖНО: {loc(c['notice'], lang)}")
        for p in c["products"]:
            if p.get("facts"):
                lines.append(f"  · {loc(p['title'], lang)}: " + "; ".join(loc(f, lang) for f in p["facts"]))
            if p.get("options") and not p.get("price_on_request"):
                variants = ", ".join(f"{option_label(o, lang)} — {o['price']} €" for o in p["options"])
            else:
                variants = {"ru": "цена по запросу", "en": "price on request"}.get(lang, "Preis auf Anfrage")
            lines.append(f"- {loc(c['name'], lang)}: {loc(p['title'], lang)} ({loc(p.get('details', ''), lang)}); {variants}; /visa/{c['key']}")
    for g in CONSULAR_GROUPS:
        for it in g["items"]:
            lines.append(f"- {loc(g['name'], lang)}: {loc(it['title'], lang)} — {it['price']} €; /consular")
    from .insurance import digest as insurance_digest  # поздний импорт: insurance сам импортирует catalog
    if insurance_digest(lang):
        lines.append(insurance_digest(lang))
    from .tickets import digest as tickets_digest
    if tickets_digest(lang):
        lines.append(tickets_digest(lang))
    for g in DOCUMENT_GROUPS:
        for it in g["items"]:
            variants = (", ".join(f"{option_label(o, lang)} — {o['price']} €" for o in it["options"]) if it.get("options")
                        else {"ru": "оценка бесплатно", "en": "free estimate"}.get(lang, "Schätzung kostenlos"))
            lines.append(f"- {loc(g['name'], lang)}: {loc(it['title'], lang)} ({loc(it.get('details', ''), lang)}); {variants}; /order/{it['key']}")
    return "\n".join(lines)


def get_service(key: str) -> dict | None:
    return CATALOG.get(key)


def parse_number(value: str) -> float | int:
    """«1.500,50», «1500.5», «1 500» → число. Отрицательные и нечисла — ValueError."""
    v = value.strip().replace(" ", "").replace("€", "").replace("%", "")
    if "," in v and "." in v:
        v = v.replace(".", "").replace(",", ".") if v.rfind(",") > v.rfind(".") else v.replace(",", "")
    elif "." in v and all(len(part) == 3 for part in v.split(".")[1:]):
        v = v.replace(".", "")  # 1.500 — немецкая запись тысяч
    else:
        v = v.replace(",", ".")
    n = float(v)
    if n < 0 or n != n or n > 1e9:
        raise ValueError(value)
    return int(n) if n.is_integer() else round(n, 2)


def validate_answers(svc: dict, raw: dict[str, str], lang: str) -> tuple[dict, dict]:
    """Вернуть (очищенные ответы, ошибки по ключам полей). Пустые необязательные поля пропускаются."""
    cleaned: dict[str, str] = {}
    errors: dict[str, str] = {}
    for f in svc["fields"]:
        key = f["key"]
        if not active(f, {**raw, **cleaned}):
            continue  # скрытое условное поле: ответ не нужен и не сохраняется
        value = (raw.get(key) or "").strip()
        max_len = 2000 if f["type"] == "textarea" else 300
        if len(value) > max_len:
            errors[key] = "too_long"
            continue
        if not value:
            if f.get("required"):
                errors[key] = "required"
            continue
        if f["type"] == "date":
            try:
                date.fromisoformat(value)
            except ValueError:
                errors[key] = "bad_date"
                continue
        if f["type"] == "number":
            try:
                value = str(parse_number(value))
            except ValueError:
                errors[key] = "bad_number"
                continue
        if f["type"] == "select" and value not in {c["value"] for c in f["choices"]}:
            errors[key] = "bad_choice"
            continue
        cleaned[key] = value
    return cleaned, errors


def progress(svc: dict, answers: dict, documents) -> dict:
    """Готовность дела: обязательные поля и документы."""
    req_fields = [f["key"] for f in svc["fields"] if f.get("required") and active(f, answers)]
    req_docs = [d["kind"] for d in svc["documents"] if d.get("required")]
    uploaded = {d.kind for d in documents}
    missing_fields = [k for k in req_fields if not answers.get(k)]
    missing_docs = [k for k in req_docs if k not in uploaded]
    total = len(req_fields) + len(req_docs)
    done = total - len(missing_fields) - len(missing_docs)
    return {
        "percent": int(100 * done / total) if total else 100,
        "missing_fields": missing_fields,
        "missing_docs": missing_docs,
        "complete": not missing_fields and not missing_docs,
    }
