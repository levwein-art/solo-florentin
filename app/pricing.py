"""Формула цены для услуг, которые делает ИИ под контролем сотрудника.

Себестоимость = токены Claude + мощность + инфраструктура + время сотрудника.
Цена = (себестоимость + запас на риск) + прибыль до налога (маржа после налога / (1 − ставка налога)) → нетто → + НДС.
Все допущения — в services/_pricing.yaml; здесь только арифметика, чтобы владелец мог менять числа без кода.
"""
import re

import yaml

from . import config

PACKAGE_KEYS = ("mtok_in", "mtok_out", "ai_hours", "staff_hours")


def load() -> dict:
    path = config.SERVICES_DIR / "_pricing.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


P = load()


def _add(total: dict, pkg: dict, times: float = 1.0) -> None:
    for k in PACKAGE_KEYS:
        total[k] = total.get(k, 0.0) + float(pkg.get(k, 0)) * times


def token_eur(mtok_in: float, mtok_out: float, p: dict | None = None) -> float:
    t = (p or P)["tokens"]
    share = float(t["cache_share"])
    usd = (mtok_in * (share * t["usd_per_mtok_cache_read"] + (1 - share) * t["usd_per_mtok_input"])
           + mtok_out * t["usd_per_mtok_output"])
    return usd * float(t["usd_to_eur"])


def price(work: dict, express: bool = False, p: dict | None = None, with_order_overhead: bool = True) -> dict:
    """Разбивка цены для объёма работ {mtok_in, mtok_out, ai_hours, staff_hours}. Все суммы в евро."""
    p = p or P
    staff_hours = max(float(work.get("staff_hours", 0)), float(p["staff"]["min_hours"]))
    lines = {
        "tokens": token_eur(float(work.get("mtok_in", 0)), float(work.get("mtok_out", 0)), p),
        "compute": float(work.get("ai_hours", 0)) * float(p["compute"]["eur_per_ai_hour"]),
        "infra": float(p["infra"]["eur_per_order"]) if with_order_overhead else 0.0,
        "staff": staff_hours * float(p["staff"]["eur_per_hour"]),
    }
    cost = sum(lines.values())
    risk = cost * p["risk_buffer_pct"] / 100
    base = cost + risk
    margin_after_tax = base * p["margin_pct"] / 100
    income_rate = p["tax"]["income_pct"] / 100
    profit_before_tax = margin_after_tax / (1 - income_rate) if income_rate < 1 else margin_after_tax
    net = base + profit_before_tax
    if express:
        net *= 1 + p["express_pct"] / 100
    vat = net * p["tax"]["vat_pct"] / 100
    gross = net + vat
    return {
        **{k: round(v, 2) for k, v in lines.items()},
        "staff_hours": round(staff_hours, 1), "ai_hours": round(float(work.get("ai_hours", 0)), 1),
        "mtok_in": round(float(work.get("mtok_in", 0)), 2), "mtok_out": round(float(work.get("mtok_out", 0)), 2),
        "cost": round(cost, 2), "risk": round(risk, 2),
        "income_tax": round((net - base) * income_rate, 2),
        "profit": round((net - base) * (1 - income_rate), 2),
        "net": round(net, 2), "vat": round(vat, 2), "gross": round(gross, 2),
        "gross_rounded": round_price(gross), "express": express,
    }


def round_price(value: float) -> int:
    """Цена для клиента: вверх до ближайших 10 € (до 1000 €) или 50 € (дороже)."""
    step = 10 if value < 1000 else 50
    return int(-(-value // step) * step)


def fixed_price(service_key: str, express: bool = False) -> dict | None:
    work = P.get("fixed", {}).get(service_key)
    return price(work, express) if work else None


def _lines(text: str) -> int:
    return sum(1 for line in (text or "").splitlines() if re.sub(r"^[\s\-*•\d.)]+", "", line).strip())


def _items(text: str) -> int:
    """«Stripe или PayPal; WhatsApp; DATEV» → 3 позиции (строки, «;» и запятые)."""
    parts = [s for s in re.split(r"[\n;,]+", text or "") if re.sub(r"^[\s\-*•]+", "", s).strip()]
    return len(parts)


def estimate_development(answers: dict) -> dict:
    """Оценка разработки по анкете ТЗ: объём работ, разбивка цены разработки и абонемента поддержки."""
    d = P["development"]
    work: dict = {}
    factors = []
    ptype = answers.get("project_type") or "unsure"
    _add(work, d["base"].get(ptype, d["base"]["unsure"]))
    factors.append(("project_type", ptype, 1))
    features = max(_lines(answers.get("must_have", "")), int(d["min_features"]))
    _add(work, d["per_feature"], features)
    factors.append(("features", features, features))
    integrations = _items(answers.get("integrations", ""))
    if integrations:
        _add(work, d["per_integration"], integrations)
        factors.append(("integrations", integrations, integrations))
    languages = _items(re.sub(r"\(.*?\)", "", answers.get("ui_languages", "")))
    if languages > 1:
        _add(work, d["per_language"], languages - 1)
        factors.append(("languages", languages, languages - 1))
    if answers.get("starting_point") in ("improve", "replace"):
        _add(work, d["migration"])
        factors.append(("migration", answers["starting_point"], 1))
    if answers.get("design") == "needed":
        _add(work, d["design"])
        factors.append(("design", "needed", 1))
    if answers.get("personal_data") == "sensitive":
        work["staff_hours"] *= 1 + d["sensitive_data_pct"] / 100
        factors.append(("sensitive_data", f"+{d['sensitive_data_pct']}%", 1))
    result = {"work": {k: round(v, 2) for k, v in work.items()}, "factors": factors, "build": price(work)}
    support = d["support"].get(answers.get("support", ""))
    if support:
        monthly = price(support, with_order_overhead=False)
        hosting = float(P["infra"]["hosting_eur_month"])
        result["support_month"] = {**monthly, "hosting": hosting,
                                   "gross_rounded": round_price(monthly["gross"] + hosting * (1 + P["tax"]["vat_pct"] / 100))}
    return result


def applies_to_development(svc: dict) -> bool:
    return svc.get("key") in ("dev-request", "tech-spec")
