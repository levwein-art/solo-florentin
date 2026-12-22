"""Общая часть партнёрских ссылок (страховки, билеты): каталог из YAML, сборка ссылки, проверки.

Мы только даём рекламную ссылку и считаем переход; ничего не продаём и не оформляем. Адреса берутся из каталога
или из панели «Подключения», поэтому /go/... не может стать открытым редиректом.
"""
from urllib.parse import quote, urlsplit

import yaml

from . import config

HANSEMERKUR_HOST = "https://secure.hmrv.de"
HANSEMERKUR_PATHS = ("/rvw-ba/initBa.jsp", "/web/ba/initBa.jsp")


def load(filename: str, kinds_field: str, kinds: tuple[str, ...]) -> tuple[dict, list[dict]]:
    path = config.SERVICES_DIR / filename
    if not path.exists():
        return {}, []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    partners, offers = data.get("partners", {}) or {}, data.get("offers", []) or []
    seen = set()
    for o in offers:
        if (o.get(kinds_field) not in kinds or o.get("partner") not in partners or not is_https(o.get("url", ""))
                or o.get("key") in seen):
            raise ValueError(f"{filename}: ошибка в {o.get('key')}")
        seen.add(o["key"])
        o["partner_name"] = partners[o["partner"]]["name"]
    return partners, offers


def is_https(url: str) -> bool:
    url = (url or "").strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.netloc) and not any(c.isspace() for c in url)


def awin_url(mid, target: str, click_ref: str = "") -> str:
    url = (f"https://www.awin1.com/cread.php?awinmid={mid}&awinaffid={quote(config.AWIN_AFFILIATE_ID)}"
           f"&ued={quote(target, safe='')}")
    return url + (f"&clickref={quote(click_ref)}" if click_ref else "")


def hansemerkur_url(hm: dict, locale: str = "de_DE") -> str:
    """Онлайн-заключение HanseMerkur под номером агентуры владельца. hm: {baid, sub?, path?, popup?}."""
    path = hm.get("path", HANSEMERKUR_PATHS[0])
    if path not in HANSEMERKUR_PATHS:
        raise ValueError(path)
    url = f"{HANSEMERKUR_HOST}{path}?baid={int(hm['baid'])}"
    if hm.get("sub") is not None:
        url += f"&subBaId={int(hm['sub'])}"
    url += f"&adnr={quote(config.HANSEMERKUR_ADNR)}&locale={locale}"
    return url + ("&wt=POPUP" if hm.get("popup", True) else "")
