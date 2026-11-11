"""Шаг 2. Обычный код (без ИИ): проверки сумм и бизнес-правила -> план действий."""
from dataclasses import dataclass, field
from datetime import date, datetime

PROMO_MIN_PLEDGE = 200_000  # залог от этой суммы обнуляет акцию


@dataclass
class Step:
    kind: str  # set_promo | pay_deposit | pay_account | pay_membership | create_certificate | create_next
    text: str  # строка для подтверждения косметологом
    args: dict = field(default_factory=dict)


@dataclass
class Plan:
    client: str
    time: str
    visit_date: date
    steps: list = field(default_factory=list)
    questions: list = field(default_factory=list)


def money(n: int) -> str:
    return f"{n:,}".replace(",", " ") + " ₸"


def norm_time(t: str) -> str:
    h, m = t.split(":")
    return f"{int(h):02d}:{m}"


def next_datetime(nv: dict, today: date) -> datetime:
    """Год не указывают, берём ближайшую будущую дату."""
    h, m = norm_time(nv["time"]).split(":")
    dt = datetime(today.year, nv["month"], nv["day"], int(h), int(m))
    if dt.date() < today:
        dt = dt.replace(year=today.year + 1)
    return dt


def build_plan(p: dict, today: date) -> Plan:
    rd = p.get("report_date")
    visit_date = date(today.year, rd["month"], rd["day"]) if rd else today
    plan = Plan(p["client"], norm_time(p["time"]), visit_date)
    q = plan.questions
    q.extend(p.get("questions") or [])

    services = p.get("main_services") or []
    payments = p.get("payments") or []
    deposit = p.get("deposit_used") or 0
    pledge = p.get("pledge") or 0
    membership = bool(p.get("membership_visit"))
    promo = bool(p.get("promo"))
    cash_like = [x for x in payments if x["method"] in ("cash", "transfer")]
    paid_new = sum(x["amount"] for x in cash_like)

    # --- проверки сумм ---
    if not membership:
        expected = sum(s["price"] for s in services)
        if expected != deposit + paid_new:
            q.append(f"Услуги {money(expected)}, а оплачено {money(deposit + paid_new)}. Что не так?")
    if p.get("total") and p["total"] != paid_new + pledge:
        q.append(f"«Итого» {money(p['total'])}, а оплаты + залог = {money(paid_new + pledge)}.")
    if pledge and not cash_like:
        q.append("Чем оплачен залог (наличные или перевод)?")
    if not p.get("next_visit"):
        q.append("Не указана дата следующей записи.")
    if promo and pledge < PROMO_MIN_PLEDGE:
        q.append(f"Акция, но залог меньше {money(PROMO_MIN_PLEDGE)}. Как оформить?")
    if q:
        return plan  # пока есть вопросы, ничего не делаем

    # --- шаги ---
    if promo:
        price = services[0]["price"]
        plan.steps.append(Step("set_promo", f"Акцию обнулить, добавить «+предоплата» {money(price)}",
                               {"price": price}))
    if deposit:
        plan.steps.append(Step("pay_deposit", f"Списать с депозита {money(deposit)}", {"amount": deposit}))
    for x in cash_like:
        label = "наличные" if x["method"] == "cash" else "перевод"
        plan.steps.append(Step("pay_account", f"Оплата: {label} {money(x['amount'])}",
                               {"method": x["method"], "amount": x["amount"]}))
    if membership:
        plan.steps.append(Step("pay_membership", "Списать визит с абонемента", {}))
    pay_method = cash_like[0]["method"] if cash_like else None
    if pledge:
        plan.steps.append(Step("create_certificate", f"Сертификат на залог {money(pledge)}",
                               {"amount": pledge, "method": pay_method}))

    nv = next_datetime(p["next_visit"], today)
    parts = []
    if membership:
        parts.append("{balance}")  # остаток абонемента подставит executor после списания
    if pledge:
        parts.append(f"пред {pledge // 1000}к")
    plan.steps.append(Step(
        "create_next",
        f"След. запись {nv:%d.%m %H:%M}, услуга: {p.get('next_service') or 'та же'}, статус «ожидает»",
        {"dt": nv, "service": p.get("next_service"), "comment_template": " ".join(parts)},
    ))
    return plan
