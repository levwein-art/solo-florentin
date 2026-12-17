"""Single-stop voucher renderer. The approved issuer is configured by the operator."""
from io import BytesIO
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont


def render_pdf(data, number, issuer, demo):
    font = next((p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                             "C:/Windows/Fonts/arial.ttf",
                             "/Library/Fonts/Arial Unicode.ttf") if Path(p).exists()), None)
    if not font:
        raise ValueError("Install DejaVu Sans")
    if "VC" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("VC", font))
    buf = BytesIO()
    c = Canvas(buf, pagesize=(595,842))
    c.setTitle("Visum Center | Tourist voucher")
    ink, sea = "#16334a", "#006e68"
    def line(x,y,s,w=510,size=11,color=ink):
        if any(ord(ch) not in pdfmetrics.getFont("VC").face.charWidths for ch in s):
            raise ValueError("Unsupported character")
        size = min(size, size*w/max(1,pdfmetrics.stringWidth(s,"VC",size)))
        if size < 8:
            raise ValueError("Text too long")
        c.setFillColor(color)
        c.setFont("VC",size)
        c.drawString(x,y,s)
    c.setFillColor(ink)
    c.rect(0,727,595,115,fill=1,stroke=0)
    line(40,803,"VISUM CENTER    /    RUSSIA",size=11,color="#91ded0")
    line(40,758,"Туристический ваучер",size=25,color="white")
    line(40,696,number,size=15,color=sea)
    line(40,668,issuer)
    line(40,625,"01    Размещение   /   Accommodation",size=13,color=sea)
    line(40,598,data["city"]+"   ·   "+data["hotel"])
    line(40,578,data["address"])
    line(40,554,data["from"]+"   —   "+data["to"])
    line(40,511,"02    Туристы   /   Travellers",size=13,color=sea)
    for i,person in enumerate(data["people"]):
        y=483-i*48
        line(40,y,str(i+1).zfill(2),color=sea)
        line(68,y,person[0],485)
        line(68,y-16,"   /   ".join(person[1:]),485,9)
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
    c.save()
    return buf.getvalue()
