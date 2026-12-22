"""Машиночитаемая строка паспорта (ICAO 9303) из офисного сканера Rochford Thompson RTE6701 или введённая вручную.

Сканер отдаёт строки OCR в рамке протокола (SOH, длина, STX, флаг, строки через CR, ETX); нечитаемый символ
приходит как «_» или «*». Мы убираем рамку, находим строки паспорта или ID-карты и сверяем контрольные цифры:
поле с неверной контрольной цифрой в анкету не попадает."""
import re
import unicodedata
from datetime import date

# поле из строки паспорта → ключ поля анкеты
FIELDS = {
    "surname": "last_name_latin", "given_names": "first_name_latin", "birth_date": "birth_date", "sex": "sex",
    "nationality": "citizenship", "passport_number": "passport_number", "expiry_date": "passport_expiry_date",
}
COUNTRIES = {
    "D": "Germany", "AUT": "Austria", "CHE": "Switzerland", "NLD": "Netherlands", "FRA": "France", "ITA": "Italy", "POL": "Poland",
    "ESP": "Spain", "BEL": "Belgium", "GBR": "United Kingdom", "USA": "United States", "RUS": "Russia", "UKR": "Ukraine",
    "BLR": "Belarus", "KAZ": "Kazakhstan", "UZB": "Uzbekistan", "KGZ": "Kyrgyzstan", "MDA": "Moldova", "GEO": "Georgia",
    "ARM": "Armenia", "AZE": "Azerbaijan", "LTU": "Lithuania", "LVA": "Latvia", "EST": "Estonia", "TUR": "Turkey", "ISR": "Israel",
    "CZE": "Czech Republic", "SVK": "Slovakia", "HUN": "Hungary", "ROU": "Romania", "BGR": "Bulgaria", "HRV": "Croatia",
    "SRB": "Serbia", "GRC": "Greece", "PRT": "Portugal", "DNK": "Denmark", "SWE": "Sweden", "NOR": "Norway", "FIN": "Finland",
    "LUX": "Luxembourg", "IRL": "Ireland", "CHN": "China", "IND": "India", "VNM": "Vietnam",
}
UMLAUTS = str.maketrans({"Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "SS", "ẞ": "SS", "Å": "AA", "Ø": "OE", "Æ": "AE"})


class MrzError(ValueError):
    pass


def check_digit(s: str) -> str:
    total = 0
    for i, c in enumerate(s):
        v = 0 if c == "<" else int(c) if c.isdigit() else ord(c) - 55
        total += v * (7, 3, 1)[i % 3]
    return str(total % 10)


def _lines(raw: str) -> list[str]:
    text = raw.upper()
    if "\x02" in text:
        text = text[text.rindex("\x02") + 1:]  # до последнего STX — длина и адрес протокола
    out = []
    for part in re.split(r"[\x00-\x1f]+", text):
        s = part.replace(" ", "")
        if len(s) in (31, 37, 45) and s[0] == "0":
            s = s[1:]  # флаг сканера перед первой строкой
        if len(s) in (30, 36, 44) and re.fullmatch(r"[A-Z0-9<_*]+", s):
            out.append(s)
    return out


def _date(s: str, birth: bool, today: date) -> str:
    try:
        yy, mm, dd = int(s[:2]), int(s[2:4]), int(s[4:6])
        year = 2000 + yy
        if birth and date(year, mm, dd) > today:
            year -= 100
        return date(year, mm, dd).isoformat()
    except ValueError:
        return ""


def parse(raw: str, today: date | None = None) -> tuple[dict, list[str]]:
    """(данные паспорта, поля, которые прочитались ненадёжно). MrzError, если строк паспорта нет."""
    today = today or date.today()
    lines = _lines(raw or "")
    if len(lines) >= 2 and len(lines[-1]) == len(lines[-2]) in (44, 36):
        a, b = lines[-2:]
        names, number, num_check = a[5:], b[0:9], b[9]
        nat, birth, sex, exp = b[10:13], b[13:20], b[20], b[21:28]
        kind = a[0]
    elif len(lines) >= 3 and all(len(x) == 30 for x in lines[-3:]):
        a, b, names = lines[-3:]
        number, num_check, nat, birth, sex, exp = a[5:14], a[14], b[15:18], b[0:7], b[7], b[8:15]
        kind = a[0]
    else:
        raise MrzError("no mrz")
    if kind not in "PIACV":
        raise MrzError("not a travel document")
    unread = re.compile(r"[_*]")
    data, bad = {}, []

    def put(key, value, ok):
        if ok and value:
            data[key] = value
        else:
            bad.append(key)

    surname, _, given = names.partition("<<")
    # длинное имя обрезается в самой строке паспорта: последний символ занят, хвоста нет
    truncated = not names.endswith("<")
    clean = lambda s: " ".join(s.replace("<", " ").split())  # noqa: E731
    put("surname", clean(surname), not unread.search(surname) and not (truncated and not given))
    put("given_names", clean(given), not unread.search(given) and not truncated)
    ok = lambda s, c: not unread.search(s + c) and check_digit(s) == ("0" if c == "<" else c)  # noqa: E731
    put("passport_number", number.replace("<", ""), ok(number, num_check))
    put("birth_date", _date(birth, True, today), ok(birth[:6], birth[6]))
    put("expiry_date", _date(exp, False, today), ok(exp[:6], exp[6]))
    code = nat.replace("<", "")
    put("nationality", COUNTRIES.get(code, code), not unread.search(nat))
    if sex in "MF":
        data["sex"] = sex.lower()
    elif sex != "<":
        bad.append("sex")
    return data, bad


def _norm(v: str) -> str:
    s = unicodedata.normalize("NFKD", str(v).upper().translate(UMLAUTS))
    return "".join(c for c in s if c.isalnum())


def same(key: str, a: str, b: str) -> bool:
    """Одинаковы ли значения: Müller = MUELLER, дефис = пробел, Deutsch = Germany."""
    if _norm(a) == _norm(b):
        return True
    if key == "nationality":
        from .voucher_template import nationality
        return nationality(a) == nationality(b)
    return False


def compare(svc: dict, answers: dict, data: dict) -> list[dict]:
    """Строки для сотрудника: что в анкете, что в паспорте. state: new — пусто, same — совпало, diff — расходится."""
    keys = {f["key"]: f for f in svc["fields"]}
    rows = []
    for src, key in FIELDS.items():
        if key not in keys or not data.get(src):
            continue
        old = str(answers.get(key) or "")
        state = "new" if not old else "same" if same(src, old, data[src]) else "diff"
        rows.append({"key": key, "label": keys[key]["label"], "old": old, "new": data[src], "state": state})
    return rows
