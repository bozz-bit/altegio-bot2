"""Утверждённый пользователем прайс с фотографий. Цены в сумах, без конвертации.

Ограничивает новые продажи/меню узбекской сети, не лояльность уже существующих клиентов.
Фильтр не меняет цены и типы в Altegio: для продажи требуется точное совпадение.
"""
import re
from decimal import Decimal, InvalidOperation

PHOTO_PRICE_CHAINS = frozenset({1142942})
ZONE_PRICES = {"S": 99000, "M": 307000, "L": 332000, "XL": 411000}
COMPLEX_BASE_PRICES = {1: 605000, 2: 702000, 3: 780000, 4: 811000, 5: 900000, 6: 1085000}
COMPLEX_SESSION_PRICES = {
    1: {3: 568700, 5: 532400, 7: 496100, 9: 459800},
    2: {3: 659880, 5: 617760, 7: 575640, 9: 533520},
    3: {3: 733200, 5: 686400, 7: 639600, 9: 592800},
    4: {3: 762340, 5: 713680, 7: 665020, 9: 616360},
    5: {3: 846000, 5: 792000, 7: 738000, 9: 684000},
    6: {3: 1019900, 5: 954800, 7: 889700, 9: 824600},
}
COMPLEX_PRICES = {
    1: {3: 1706100, 5: 2662000, 7: 3472700, 9: 4138200},
    2: {3: 1979640, 5: 3088800, 7: 4029480, 9: 4801680},
    3: {3: 2199600, 5: 3432000, 7: 4477200, 9: 5335200},
    4: {3: 2287020, 5: 3568400, 7: 4655140, 9: 5547240},
    5: {3: 2538000, 5: 3960000, 7: 5166000, 9: 6156000},
    6: {3: 3059700, 5: 4774000, 7: 6227900, 9: 7421400},
}


def whole(value):
    try:
        number = Decimal(str(value))
        if isinstance(value, bool) or not number.is_finite() or number != number.to_integral_value():
            return None
        return int(number)
    except (InvalidOperation, ValueError, TypeError):
        return None


def identity(title):
    if not isinstance(title, str):
        return None
    value = " ".join(title.casefold().replace("ё", "е").split())
    if re.search(r"%|отбел|отлеп|массаж|\bмуж", value):
        return None
    value = re.sub(r"^(?:абонемент|абнемент)\s*", "", value)
    match = re.match(r"^(?:лэ\s*)?комплекс\s*([1-6])(?=$|\s|[хx×])", value)
    if match:
        return "complex", int(match[1])
    if re.match(r"^все\s+тело\b", value):
        return "complex", 6
    match = re.match(r"^(?:зона\s*)?(xl|хл|хl|xл|s|с|m|м|l|л)(?=$|\s|[хx×0-9])", value)
    if match:
        code = match[1].translate(str.maketrans({"х": "x", "л": "l", "м": "m", "с": "s"})).upper()
        return "zone", code
    return None


def membership_price(family, name, visits):
    if type(visits) is not int or not 1 <= visits <= 1000:
        return None
    if family == "zone":
        return ZONE_PRICES.get(name, 0) * visits if name in ZONE_PRICES else None
    return COMPLEX_PRICES.get(name, {}).get(visits) if family == "complex" else None


def applies(kind):
    return whole(kind.get("salon_group_id")) in PHOTO_PRICE_CHAINS


def approved(kind):
    if not applies(kind):
        return True  # Прайс в сумах не переносится на другую сеть/валюту.
    if (kind.get("is_archived") or kind.get("is_united_balance") is not True
            or kind.get("is_united_balance_unlimited") is not False):
        return False
    item = identity(kind.get("title", ""))
    if item is None:
        return False
    expected = membership_price(*item, whole(kind.get("united_balance_services_count")))
    return expected is not None and whole(kind.get("cost")) == expected


def display_lines(kinds):
    """Одинаковые разрешённые цены отображаются один раз; ID в данных не объединяются."""
    seen, result = set(), []
    for kind in kinds:
        item = identity(kind.get("title", "")) if applies(kind) else None
        visits = whole(kind.get("united_balance_services_count"))
        if item and visits:
            family, name = item
            title = f"Комплекс {name} ×{visits}" if family == "complex" else f"Зона {name} ×{visits}"
        else:
            title = kind.get("title", "Абонемент")
        price = whole(kind.get("cost"))
        key = (title.casefold(), price)
        if key in seen:
            continue
        seen.add(key)
        amount = f"{price:,}".replace(",", " ") if price is not None else "цена не указана"
        result.append(f"• {title} — {amount}")
    return result


def zone_formula_lines():
    return [f"Зона {name}: {price:,} × число сеансов".replace(",", " ") for name, price in ZONE_PRICES.items()]
