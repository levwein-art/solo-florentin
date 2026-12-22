"""Страховки как допродажа: только партнёрские ссылки, без консультаций (Tippgeber, не § 34d GewO).

Переход идёт через /go/insurance/<key>: считаем клик (для сверки комиссии) и уводим на страницу страховщика.
Ссылки берутся только из services/_insurance.yaml, поэтому открытого редиректа нет.

Партнёрская ссылка (первое, что задано): HanseMerkur напрямую по номеру агентуры (HANSEMERKUR_ADNR) на продукт
предложения (hm: baid/sub),
затем Awin (AWIN_AFFILIATE_ID + awin_mid партнёра), иначе обычная страница страховщика.
"""
from . import config, partner_links
from .catalog import loc

AUDIENCES = ("outbound", "incoming", "group")

PARTNERS, OFFERS = partner_links.load("_insurance.yaml", "audience", AUDIENCES)
BY_KEY = {o["key"]: o for o in OFFERS}


def _catalog() -> list[dict]:
    """Полный список продуктов HanseMerkur из файла владельца (для сотрудников)."""
    import yaml
    path = config.SERVICES_DIR / "_insurance.yaml"
    items = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("hm_catalog", []) if path.exists() else []
    for it in items:
        partner_links.hansemerkur_url(it)  # проверка: baid число, путь из разрешённых
    return items


HM_CATALOG = _catalog()
for _o in OFFERS:
    if _o.get("hm"):
        partner_links.hansemerkur_url(_o["hm"])


def catalog_links() -> list[dict]:
    """Список для страницы «Партнёры»: название и готовая ссылка (пусто, пока не задан номер агентуры)."""
    return [{"name": it["name"], "url": partner_links.hansemerkur_url(it) if config.HANSEMERKUR_ADNR else ""}
            for it in HM_CATALOG]


def offers(audience: str | None = None) -> list[dict]:
    return [o for o in OFFERS if audience is None or o["audience"] == audience]


def channel(offer: dict) -> str:
    """Через что идёт комиссия: hansemerkur | awin | '' (обычная ссылка)."""
    p = PARTNERS[offer["partner"]]
    if offer.get("hm") and config.HANSEMERKUR_ADNR:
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
        return partner_links.hansemerkur_url(offer["hm"])
    if ch == "awin":
        return partner_links.awin_url(p["awin_mid"], offer["url"], click_ref)
    return offer["url"]


def digest(lang: str) -> str:
    """Строка для бота: что у нас есть по страховкам и чего мы не делаем."""
    titles = "; ".join(loc(o["title"], lang) for o in OFFERS)
    return (f"- Travel insurance: we do NOT sell, compare or advise on insurance. We only link to partner offers "
            f"({titles}) at /insurance. Never recommend a tariff, never promise discounts.") if OFFERS else ""
