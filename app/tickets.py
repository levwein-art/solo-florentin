"""Билеты (самолёт, поезд, автобус) как допродажа: только партнёрские ссылки, мы не продаём и не бронируем.

Переход идёт через /go/ticket/<key>: считаем клик в той же таблице, что и страховки, и уводим к партнёру.
Партнёрскую ссылку суперадмин вставляет в «Подключения → Билеты» (поле на каждого партнёра из _tickets.yaml);
без неё — Awin (если у партнёра есть awin_mid) или обычная страница партнёра.
"""
import os

from . import config, partner_links
from .catalog import loc

KINDS = ("flight", "train", "bus", "mixed")

PARTNERS, OFFERS = partner_links.load("_tickets.yaml", "kind", KINDS)
BY_KEY = {o["key"]: o for o in OFFERS}


def link_field(partner_key: str) -> str:
    """Имя настройки в config, где лежит партнёрская ссылка этого партнёра."""
    return "TICKET_LINK_" + partner_key.upper().replace("-", "_")


# значения из окружения; панель «Подключения» накладывает свои поверх
for _key in PARTNERS:
    if not hasattr(config, link_field(_key)):
        setattr(config, link_field(_key), os.getenv(link_field(_key), "").strip())


def offers(kind: str | None = None) -> list[dict]:
    return [o for o in OFFERS if kind is None or o["kind"] == kind]


def channel(offer: dict) -> str:
    """link — ссылка из панели, awin — Awin, '' — обычная ссылка без комиссии."""
    if partner_links.is_https(getattr(config, link_field(offer["partner"]), "")):
        return "link"
    if PARTNERS[offer["partner"]].get("awin_mid") and config.AWIN_AFFILIATE_ID:
        return "awin"
    return ""


def affiliated(offer: dict) -> bool:
    return bool(channel(offer))


def target_url(offer: dict, click_ref: str = "") -> str:
    ch = channel(offer)
    if ch == "link":
        return getattr(config, link_field(offer["partner"])).strip()
    if ch == "awin":
        return partner_links.awin_url(PARTNERS[offer["partner"]]["awin_mid"], offer["url"], click_ref)
    return offer["url"]


def digest(lang: str) -> str:
    titles = "; ".join(loc(o["title"], lang) for o in OFFERS)
    return (f"- Tickets: we do NOT sell or book tickets. We only link to partner booking sites ({titles}) at /tickets. "
            f"The client books and pays there; never quote fares or promise availability.") if OFFERS else ""
