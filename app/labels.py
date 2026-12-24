"""Наклейка на паспорт 29 × 90 мм для Brother QL-500: те же данные, что печатал Reiseauftrag (отчёт BARCODE):
штрихкод, имя, страна, виза, даты поездки, дата передачи в консульство и ожидаемая дата визы.

Штрихкод — Code 39, как на старых наклейках. В нём только цифры: сканер печатает как клавиатура, а цифры не зависят
от раскладки. «99» + первые 8 знаков номера дела десятичным числом + контрольная цифра."""
from . import catalog, submission
from .models import Case

PREFIX = "99"
CODE39 = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw", "3": "wnwwnnnnn", "4": "nnnwwnnnw", "5": "wnnwwnnnn",
    "6": "nnwwwnnnn", "7": "nnnwnnwnw", "8": "wnnwnnwnn", "9": "nnwwnnwnn", "*": "nwnnwnwnn",
}
NARROW, WIDE = 4, 10  # точек при 300 dpi


def _luhn(s: str) -> str:
    total = 0
    for i, c in enumerate(reversed(s)):
        d = int(c) * (2 if i % 2 == 0 else 1)
        total += d - 9 if d > 9 else d
    return str(-total % 10)


def code_for(case_id: str) -> str:
    body = PREFIX + f"{int(case_id[:8], 16):010d}"
    return body + _luhn(body)


def case_prefix(code: str) -> str | None:
    """Первые 8 знаков номера дела по штрихкоду или None, если это не наша наклейка."""
    if len(code) != 13 or not (code.isascii() and code.isdigit()) or not code.startswith(PREFIX) or _luhn(code[:-1]) != code[-1]:
        return None
    n = int(code[2:12])
    return f"{n:08x}" if n < 1 << 32 else None


def bars(code: str) -> tuple[list[tuple[int, int]], int]:
    """Полосы Code 39: [(x, ширина)] в точках и общая ширина."""
    out, x = [], 0
    for ch in f"*{code}*":
        for i, w in enumerate(CODE39[ch]):
            width = WIDE if w == "w" else NARROW
            if i % 2 == 0:
                out.append((x, width))
            x += width
        x += NARROW
    return out, x - NARROW


def _short(iso) -> str:
    s = str(iso or "")
    return f"{s[8:10]}.{s[5:7]}.{s[2:4]}" if len(s) >= 10 else ""


def label(case: Case) -> dict:
    a, svc = case.answers or {}, catalog.get_service(case.service_key) or {}
    code = code_for(case.id)
    lines, width = bars(code)
    country = catalog.get_country(svc.get("country") or "") or {}
    visa = catalog.loc(svc.get("title", case.service_key), "de").split(" (")[0]  # пояснение в скобках не помещается
    entries = next((catalog.loc(c["label"], "de") for f in svc.get("fields", []) if f["key"] == "entries"
                    for c in f.get("choices", []) if c["value"] == a.get("entries")), "")
    name = " ".join(x for x in (a.get("last_name_latin"), a.get("first_name_latin")) if x) or case.user.full_name
    return {
        "code": code, "bars": lines, "width": width, "name": name, "country": country.get("iso") or str(svc.get("country") or "")[:3].upper(),
        "visa": f"{visa}, {entries}" if entries else visa,
        "arrival": _short(a.get("arrival_date")), "departure": _short(a.get("departure_date")),
        "at_consulate": _short((case.tracking or {}).get("at_consulate")),
        "expected": _short(submission.state(case).get("decision_on")),
        "ref": f"{case.order_ref} · {case.id[:8]}" if case.order_ref else case.id[:8],
    }
