"""Документ-сервис: черновик бизнес-/финплана или ТЗ от ИИ и сборка DOCX.

Порядок: анкета клиента → finplan считает таблицы → модель пишет текст только по фактам анкеты
(чего нет — помечает [ОТКРЫТО: …]) → сотрудник правит черновик в панели → DOCX уходит клиенту.
"""
import io
import logging
import re
from datetime import date

from . import finplan, llm
from .catalog import loc

log = logging.getLogger("visumcenter.docgen")

PURPOSE_HINTS = {
    "gruendungszuschuss": "Reader: Agentur für Arbeit and the 'fachkundige Stelle' (IHK/HWK/Steuerberater). Show that the business "
                          "is viable and will support the founder within the first years (tragfähige Existenzgründung).",
    "bank": "Reader: a bank credit officer. Focus on capital requirement, repayment capacity, risks and securities.",
    "visa": "Reader: the Ausländerbehörde under § 21 AufenthG. Show economic interest or regional need, positive effects on the "
            "economy, secured financing and the founder's relevant qualification.",
    "investor": "Reader: an investor or partner. Focus on market, growth, competitive advantage and use of funds.",
    "internal": "Reader: the founder. Be practical and honest about risks.",
}

SECTIONS = {
    "business-plan": ["Executive summary", "Founder and qualification", "Business idea and offer", "Market and customers",
                      "Competition", "Marketing and sales", "Location, legal form and organisation", "Opportunities and risks",
                      "Financial plan (explain the tables)", "Next steps"],
    "financial-plan": ["Summary", "Assumptions", "Capital requirement and financing", "Profitability forecast",
                       "Liquidity plan", "Conclusion"],
    # ТЗ по структуре Lastenheft (IEEE 830 / DIN 69901, упрощённо): цель → пользователи → функции → данные → нефункциональные → приёмка
    "tech-spec": ["Introduction and purpose", "Current situation and problem", "Goals and success criteria", "Users and roles",
                  "Functional requirements (must-have, numbered FR-1, FR-2, …)", "Optional requirements (later phases)",
                  "Typical usage scenario", "Data and data protection (GDPR)", "Interfaces and integrations",
                  "Design and platforms", "Non-functional requirements (hosting, load, security, support)",
                  "Out of scope", "Timeline and budget frame", "Acceptance criteria", "Open questions"],
}
SECTIONS["dev-request"] = SECTIONS["tech-spec"]
DOC_NAMES = {"business-plan": "business plan", "financial-plan": "financial plan",
             "tech-spec": "software requirements specification (Lastenheft)",
             "dev-request": "software requirements specification (Lastenheft) for a development request"}
SPEC_HINT = ("Reader: a software developer or agency who must estimate and build the system, and the client who signs it off. "
             "Turn the client's plain-language answers into precise, testable requirements: one requirement per bullet, "
             "starting with the role ('The client can…', 'The administrator can…'), numbered FR-1, FR-2… for must-haves and "
             "OR-1, OR-2… for optional ones. Describe WHAT the system must do, not HOW to implement it; do not choose "
             "technologies unless the client named them. Where personal data is processed, note GDPR needs (EU hosting, "
             "data processing agreement, access rights, deletion). Collect everything unclear in the 'Open questions' section. "
             "Never estimate prices or development time.")
LANG_NAMES = {"de": "German", "en": "English", "ru": "Russian"}
OPEN_MARK = {"de": "[OFFEN: …]", "en": "[OPEN: …]", "ru": "[ОТКРЫТО: …]"}


def plan_lang(answers: dict) -> str:
    lang = answers.get("plan_language", "de")
    return lang if lang in LANG_NAMES else "de"


def _answers_text(svc: dict, answers: dict) -> str:
    lines = []
    for f in svc["fields"]:
        v = answers.get(f["key"])
        if not v:
            continue
        if f["type"] == "select":
            v = next((loc(c["label"], "en") for c in f["choices"] if c["value"] == v), v)
        lines.append(f"- {loc(f['label'], 'en')}: {v}")
    return "\n".join(lines)


def uses_finplan(svc: dict) -> bool:
    """Финансовые таблицы есть только у услуг с цифрами финплана (бизнес-план, финплан), не у ТЗ."""
    return svc.get("include_form") == "finance"


def system_prompt(service_key: str, answers: dict) -> str:
    lang = plan_lang(answers)
    sections = SECTIONS.get(service_key, SECTIONS["business-plan"])
    if service_key in ("tech-spec", "dev-request"):
        return (
            f"You write a professional {DOC_NAMES[service_key]} for a small or medium business in Germany. "
            f"Write the whole document in {LANG_NAMES[lang]}.\n{SPEC_HINT}\n"
            "RULES:\n"
            "- Use only facts from the questionnaire. Never invent features, numbers, names or integrations. Where a developer "
            f"would need information that is missing, write a short placeholder in the form {OPEN_MARK[lang]} so our staff can ask the client.\n"
            "- Format: Markdown with '## ' section headings, short paragraphs and '- ' bullet lists. No other Markdown, "
            "no tables, no bold.\n"
            "- Clear and unambiguous; 900–2500 words depending on how much the client wrote. Skip a section only if "
            "nothing at all is known about it, then list it under open questions.\n"
            "- Do not give legal advice; you may note where a data protection officer or lawyer should check something.\n"
            f"SECTIONS (translate the headings): {', '.join(sections)}."
        )
    return (
        f"You write a professional {DOC_NAMES.get(service_key, 'business plan')} for a founder in Germany. "
        f"Write the whole document in {LANG_NAMES[lang]}.\n"
        f"{PURPOSE_HINTS.get(answers.get('purpose', ''), PURPOSE_HINTS['internal'])}\n"
        "RULES:\n"
        "- Use only facts from the questionnaire and the calculated tables. Never invent numbers, names, customers, "
        "market figures or sources. Where a reader would expect information that is missing, write a short placeholder "
        f"in the form {OPEN_MARK[lang]} so our staff can ask the client.\n"
        "- The tables are calculated by software and will be inserted into the document automatically: do not repeat "
        "them as tables, explain them in text and quote key figures exactly as given.\n"
        "- Format: Markdown with '## ' section headings, short paragraphs and '- ' bullet lists. No other Markdown, "
        "no tables, no bold.\n"
        "- Clear, factual, persuasive but not exaggerated. 1200–2500 words for a business plan, 500–900 for a financial plan.\n"
        "- Do not give legal or tax advice; you may note where a Steuerberater should check something.\n"
        f"SECTIONS (translate the headings): {', '.join(sections)}."
    )


def build_prompt(svc: dict, answers: dict) -> tuple[str, str, dict | None]:
    lang = plan_lang(answers)
    if not uses_finplan(svc):
        return system_prompt(svc["key"], answers), f"QUESTIONNAIRE:\n{_answers_text(svc, answers)}", None
    fin = finplan.compute(answers)
    user = (f"QUESTIONNAIRE:\n{_answers_text(svc, answers)}\n\nCALCULATED TABLES:\n{finplan.as_text(fin, lang)}\n\n"
            f"Key results: break-even after drawings in year {fin['break_even_year'] or 'not within 3 years'}; "
            f"lowest account balance in year 1: {finplan.eur(fin['min_balance'])}; funding gap/surplus: {finplan.eur(fin['gap'])}.")
    return system_prompt(svc["key"], answers), user, fin


def generate_draft(svc: dict, answers: dict) -> str | None:
    system, user, _fin = build_prompt(svc, answers)
    return llm.complete(system, [{"role": "user", "content": user}], max_tokens=8000, timeout=240.0)


# ---------- DOCX ----------

def _add_runs(par, text: str) -> None:
    # **жирный** на случай, если модель всё же его использовала
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
        if part:
            par.add_run(part).bold = bool(i % 2)


def build_docx(svc: dict, answers: dict, draft: str) -> bytes:
    from docx import Document as Docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    lang = plan_lang(answers)
    doc = Docx()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)

    title = doc.add_heading(loc(svc["title"], lang), level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub = doc.add_paragraph(f"{_subject(answers)}\n{date.today().strftime('%d.%m.%Y')}")
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER

    for line in (draft or "").splitlines():
        s = line.rstrip()
        if not s.strip():
            continue
        if s.startswith("### "):
            doc.add_heading(s[4:].strip(), level=3)
        elif s.startswith("## "):
            doc.add_heading(s[3:].strip(), level=2)
        elif s.startswith("# "):
            doc.add_heading(s[2:].strip(), level=1)
        elif re.match(r"^\s*[-*•] ", s):
            _add_runs(doc.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*•] ", "", s))
        else:
            _add_runs(doc.add_paragraph(), s)

    if not uses_finplan(svc):
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    fin = finplan.compute(answers)
    doc.add_page_break()
    for t in finplan.tables(fin, lang):
        doc.add_heading(t["title"], level=2)
        table = doc.add_table(rows=1, cols=len(t["header"]))
        table.style = "Light Grid Accent 1"
        for i, h in enumerate(t["header"]):
            table.rows[0].cells[i].text = h
        for row in t["rows"]:
            cells = table.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = v
                if i:
                    cells[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        doc.add_paragraph()
    doc.add_paragraph(finplan.LABELS[lang]["note"]).runs[0].italic = True

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _subject(answers: dict) -> str:
    return str(answers.get("business_name") or answers.get("project_name") or "")


def file_name(svc: dict, answers: dict) -> str:
    base = re.sub(r"[^\w\- ]+", "", _subject(answers) or "plan")[:40].strip() or "plan"
    return f"{loc(svc['title'], plan_lang(answers))} - {base}.docx"


def is_document_service(svc: dict) -> bool:
    return svc.get("kind") == "document"


