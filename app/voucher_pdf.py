"""Voucher renderer: one or several hotels, any group size (continues on extra pages). The approved issuer is configured by the operator."""
from io import BytesIO
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from .brand import BRAND


def font_name():
    """Зарегистрировать шрифт с кириллицей (DejaVu на сервере, Arial на Windows) и вернуть его имя."""
    font = next((p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                             "C:/Windows/Fonts/arial.ttf",
                             "/Library/Fonts/Arial Unicode.ttf") if Path(p).exists()), None)
    if not font:
        raise ValueError("Install DejaVu Sans")
    if "VC" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("VC", font))
    return "VC"


def render_pdf(data, number, issuer, demo):
    font_name()
    buf = BytesIO()
    c = Canvas(buf, pagesize=(595,842))
    c.setTitle(f"{BRAND} | Tourist voucher")
    ink, sea = "#0f3d33", "#14614f"
    def line(x,y,s,w=510,size=11,color=ink):
        if any(ord(ch) not in pdfmetrics.getFont("VC").face.charWidths for ch in s):
            raise ValueError("Unsupported character")
        size = min(size, size*w/max(1,pdfmetrics.stringWidth(s,"VC",size)))
        if size < 8:
            raise ValueError("Text too long")
        c.setFillColor(color)
        c.setFont("VC",size)
        c.drawString(x,y,s)
    def header(first):
        c.setFillColor(ink)
        c.rect(0,727,595,115,fill=1,stroke=0)
        line(40,803,f"{BRAND.upper()}    /    RUSSIA",size=11,color="#b9d6cb")
        line(40,758,"Туристический ваучер" if first else "Туристический ваучер · продолжение",size=25 if first else 20,color="white")
        line(40,696,number,size=15,color=sea)
        line(40,668,issuer)

    def footer():
        c.setStrokeColor("#a3c6c3")
        c.line(40,95,555,95)
        line(40,70,"ФИО   /   Дата рождения   /   Гражданство   /   Паспорт",size=9)
        if demo:
            line(40,40,"ОБРАЗЕЦ   •   НЕ ДЛЯ ПОДАЧИ   /   NOT VALID FOR SUBMISSION",size=12,color="#a43824")
            c.saveState()
            c.setFillAlpha(.12)
            c.translate(100,245)
            c.rotate(36)
            c.setFont("VC",88)
            c.drawString(0,0,"ОБРАЗЕЦ")
            c.restoreState()

    header(True)
    y = 625
    line(40,y,"01    Размещение   /   Accommodation",size=13,color=sea)
    stays = data.get("stays") or [{"city":data["city"],"hotel":data["hotel"],"address":data["address"],
                                   "from":data["from"],"to":data["to"]}]
    y -= 27
    for st in stays:
        line(40,y,st["city"]+"   ·   "+st["hotel"])
        line(40,y-18,st["address"],size=10)
        line(40,y-34,st["from"]+"   —   "+st["to"],size=10)
        y -= 52
    y -= 6
    line(40,y,"02    Туристы   /   Travellers",size=13,color=sea)
    y -= 28
    for i,person in enumerate(data["people"]):
        if y < 120:
            footer()
            c.showPage()
            header(False)
            y = 640
        line(40,y,str(i+1).zfill(2),color=sea)
        line(68,y,person[0],485)
        line(68,y-16,"   /   ".join(person[1:]),485,9)
        y -= 44
    footer()
    c.save()
    return buf.getvalue()
