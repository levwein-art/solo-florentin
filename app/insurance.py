"""Страховки как допродажа: только партнёрские ссылки, без консультаций (Tippgeber, не § 34d GewO).

Переход идёт через /go/insurance/<key>: считаем клик (для сверки комиссии) и уводим на страницу страховщика.
Ссылки берутся только из services/_insurance.yaml, поэтому открытого редиректа нет.

Партнёрская ссылка (первое, что задано): HanseMerkur напрямую по номеру агентуры (HANSEMERKUR_ADNR),
затем Awin (AWIN_AFFILIATE_ID + awin_mid партнёра), иначе обычная страница страховщика.
"""
from . import config, partner_links
from .catalog import loc

AUDIENCES = ("outbound", "incoming")

PARTNERS, OFFERS = partner_links.load("_insurance.yaml", "audience", AUDIENCES)
BY_KEY = {o["key"]: o for o in OFFERS}


def offers(audience: str | None = None) -> list[dict]:
    return [o for o in OFFERS if audience is None or o["audience"] == audience]


def channel(offer: dict) -> str:
    """Через что идёт комиссия: hansemerkur | awin | '' (обычная ссылка)."""
    p = PARTNERS[offer["partner"]]
    if p.get("hm_ba_id") and config.HANSEMERKUR_ADNR:
        return "hansemerkur"
    if p.get("awin_mid") and config.AWIN_AFFILIATE_ID:
        return "awin"
    return ""


def affiliated(offer: dict) -> bool:
    return bool(channel(offer))


def target_url(offer: dict, click_ref: str = "") -> str:
    p = PARTNERS[offer["partner"]]
    ch = channel(offer)
    if ch == "hansemerkur":
        return partner_links.hansemerkur_url(p["hm_ba_id"])
    if ch == "awin":
        return partner_links.awin_url(p["awin_mid"], offer["url"], click_ref)
    return offer["url"]


def digest(lang: str) -> str:
    """Строка для бота: что у нас есть по страховкам и чего мы не делаем."""
    titles = "; ".join(loc(o["title"], lang) for o in OFFERS)
    return (f"- Travel insurance: we do NOT sell, compare or advise on insurance. We only link to partner offers "
            f"({titles}) at /insurance. Never recommend a tariff, never promise discounts.") if OFFERS else ""
