"""Ваучер на бланке российского партнёра (как в Reiseauftrag): данные туриста впечатываются в поля
PDF-бланка туроператора (например, Expo-Tour, РТО 017627), бланк с печатью остаётся как есть.

Поля формы не заполняются средствами PDF (это ненадёжно и не держит кириллицу): мы берём координаты полей,
печатаем текст поверх страницы шрифтом DejaVu, а сами поля и их старые значения удаляем."""
import io
from datetime import date

from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas

from .voucher_pdf import font_name

MULTILINE = 1 << 12

NATIONALITY_RU = {
    "germany": "ГЕРМАНИЯ", "deutschland": "ГЕРМАНИЯ", "de": "ГЕРМАНИЯ", "deu": "ГЕРМАНИЯ", "d": "ГЕРМАНИЯ", "германия": "ГЕРМАНИЯ",
    "deutsch": "ГЕРМАНИЯ", "german": "ГЕРМАНИЯ", "немецкое": "ГЕРМАНИЯ",
    "austria": "АВСТРИЯ", "österreich": "АВСТРИЯ", "at": "АВСТРИЯ", "switzerland": "ШВЕЙЦАРИЯ", "schweiz": "ШВЕЙЦАРИЯ", "ch": "ШВЕЙЦАРИЯ",
    "netherlands": "НИДЕРЛАНДЫ", "niederlande": "НИДЕРЛАНДЫ", "nl": "НИДЕРЛАНДЫ", "france": "ФРАНЦИЯ", "frankreich": "ФРАНЦИЯ", "fr": "ФРАНЦИЯ",
    "italy": "ИТАЛИЯ", "italien": "ИТАЛИЯ", "it": "ИТАЛИЯ", "poland": "ПОЛЬША", "polen": "ПОЛЬША", "pl": "ПОЛЬША",
    "spain": "ИСПАНИЯ", "spanien": "ИСПАНИЯ", "es": "ИСПАНИЯ", "belgium": "БЕЛЬГИЯ", "belgien": "БЕЛЬГИЯ", "be": "БЕЛЬГИЯ",
    "united kingdom": "ВЕЛИКОБРИТАНИЯ", "uk": "ВЕЛИКОБРИТАНИЯ", "usa": "США", "united states": "США", "us": "США",
}
ENTRIES_RU = {"single": "ОДНОКРАТНАЯ", "double": "ДВУКРАТНАЯ", "multiple": "МНОГОКРАТНАЯ"}
PURPOSE = {"tourist": "TOURISM", "business": "BUSINESS", "private": "PRIVATE"}


def nationality(value: str) -> str:
    v = (value or "").strip()
    return NATIONALITY_RU.get(v.casefold(), v.upper())


def ru_date(iso: str) -> str:
    return f"{iso[8:10]}.{iso[5:7]}.{iso[:4]}" if iso else ""


def route_text(data: dict) -> str:
    stays = data.get("stays") or [{"hotel": data["hotel"], "address": data["address"]}]
    return "; ".join(f'"{s["hotel"]}", {s["address"]}' for s in stays).upper()


def values_for(answers: dict, data: dict, number: str, issued: date) -> dict:
    """Значения полей бланка Expo-Tour для одного туриста (имена полей бланка из Reiseauftrag)."""
    route = route_text(data)
    return {
        "DocumentNr": number,
        "Multiplicity": ENTRIES_RU.get(answers.get("entries", "single"), "ОДНОКРАТНАЯ"),
        "Nationality": nationality(answers.get("citizenship", "")),
        "VisaFromDate": ru_date(data["from"]), "VisaToDate": ru_date(data["to"]), "Txt1": "-",
        "Birthday": ru_date(answers.get("birth_date", "")),
        "Sex": {"m": "М", "f": "Ж"}.get(answers.get("sex", ""), ""),
        "TravelDocumentNr": (answers.get("passport_number") or "").replace(" ", "").upper(),
        "VisaType": PURPOSE.get(answers.get("purpose", ""), "TOURISM"),
        "LastName": (answers.get("last_name_latin") or "").upper(),
        "FirstName": (answers.get("first_name_latin") or "").upper(),
        "RouteWithAccommodation": route, "Route": route,
        "DocumentDate": issued.strftime("%d.%m.%Y"),
    }


def field_rects(template: bytes) -> dict[str, list[tuple[list[float], int]]]:
    out: dict = {}
    page = PdfReader(io.BytesIO(template)).pages[0]
    for ref in page.get("/Annots") or []:
        a = ref.get_object()
        parent = a.get("/Parent")
        parent = parent.get_object() if parent is not None else {}
        name = a.get("/T") or parent.get("/T")
        if name is None or "/Rect" not in a:
            continue
        ff = int(a.get("/Ff", 0) or parent.get("/Ff", 0) or 0)
        out.setdefault(str(name), []).append(([float(x) for x in a["/Rect"]], ff))
    return out


def check_template(template: bytes) -> list[str]:
    """Проверка загружаемого бланка: одна страница и нужные поля. Вернуть список полей бланка."""
    reader = PdfReader(io.BytesIO(template))
    if len(reader.pages) != 1:
        raise ValueError("Бланк должен быть из одной страницы")
    names = field_rects(template)
    missing = {"DocumentNr", "LastName", "FirstName", "TravelDocumentNr", "Birthday"} - set(names)
    if missing:
        raise ValueError("В бланке нет полей: " + ", ".join(sorted(missing)))
    return sorted(names)


def _overlay(template: bytes, values: dict, demo: bool) -> bytes:
    page = PdfReader(io.BytesIO(template)).pages[0]
    w, h = float(page.mediabox.width), float(page.mediabox.height)
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(w, h))
    font = font_name()
    for key, rects in field_rects(template).items():
        text = str(values.get(key) or "")
        if not text:
            continue
        for (x1, y1, x2, y2), ff in rects:
            width, height = x2 - x1, y2 - y1
            size = min(10.0, height * 0.7)
            if ff & MULTILINE:
                lines, cur = [], ""
                for word in text.split():
                    t = (cur + " " + word).strip()
                    if pdfmetrics.stringWidth(t, font, size) <= width - 4:
                        cur = t
                    else:
                        lines.append(cur)
                        cur = word
                lines.append(cur)
                c.setFont(font, size)
                y = y2 - size - 3
                for ln in lines:
                    if y < y1 - 2:
                        break
                    c.drawString(x1 + 2, y, ln)
                    y -= size * 1.15
            else:
                sz = size
                while pdfmetrics.stringWidth(text, font, sz) > width - 4 and sz > 5:
                    sz -= 0.5
                c.setFont(font, sz)
                c.drawString(x1 + 2, y1 + (height - sz) / 2 + 1, text)
    if demo:
        c.saveState()
        c.setFillColor("#a43824")
        c.setFillAlpha(.25)
        c.setFont(font, 44)
        c.translate(w * .22, h * .3)
        c.rotate(25)
        c.drawString(0, 0, "ОБРАЗЕЦ · НЕ ДЛЯ ПОДАЧИ")
        c.restoreState()
    c.save()
    return buf.getvalue()


def fill(template: bytes, values: dict, demo: bool) -> bytes:
    """Один лист ваучера. Старые поля формы (и вписанные в них данные прошлых клиентов) удаляются."""
    overlay = PdfReader(io.BytesIO(_overlay(template, values, demo))).pages[0]
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(template)))
    page = writer.pages[0]
    if "/Annots" in page:
        del page[NameObject("/Annots")]
    if "/AcroForm" in writer._root_object:
        del writer._root_object[NameObject("/AcroForm")]
    page.merge_page(overlay)
    writer.compress_identical_objects(remove_duplicates=False, remove_unreferenced=True)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def merge(pdfs: list[bytes]) -> bytes:
    writer = PdfWriter()
    for pdf in pdfs:
        writer.append(PdfReader(io.BytesIO(pdf)))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
