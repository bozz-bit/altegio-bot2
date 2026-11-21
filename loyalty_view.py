"""Реальное чтение лояльности по просьбе пользователя. Никаких изменений."""
import asyncio
import re
from decimal import Decimal, InvalidOperation

from altegio import AltegioError


def is_loyalty_request(text):
    value = " ".join(text.casefold().replace("ё", "е").split())
    return bool(re.search(r"лояльност", value) and re.search(r"посмотр|провер|смотри|покажи|показать", value))


def display_amount(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0:
            raise ValueError
        return format(number, ",f").rstrip("0").rstrip(".").replace(",", " ") if number != number.to_integral_value() else f"{int(number):,}".replace(",", " ")
    except (ValueError, InvalidOperation):
        return "не указана"


async def read_loyalty(alt, expected):
    raw = await alt._raw_record(expected.id)
    current = alt._appointment(raw)
    if current.client_id != expected.client_id:
        raise AltegioError("Клиент записи изменился. Выберите клиента заново.")
    phone = (raw.get("client") or {}).get("phone")
    if not phone:
        raise AltegioError("В карточке клиента нет телефона для проверки лояльности.")
    memberships, certificates = await asyncio.gather(*(
        alt._request("GET", path, params={"location_id": alt.location_id, "phone": phone})
        for path in ("/loyalty/memberships", "/loyalty/gift_cards")))
    members, cards = memberships["data"], certificates["data"]
    if not isinstance(members, list) or not isinstance(cards, list):
        raise AltegioError("Altegio не вернул список лояльности клиента.")
    lines = [f"Проверено в Altegio: {current.client_name}.", "Абонементы:"]
    for member in members[:20]:
        kind = member.get("type") or {}
        title = str(kind.get("title") or "Абонемент")[:160]
        balance = str(member.get("balance_string") or member.get("united_balance", member.get("united_balance_services_count", "не указан")))[:180]
        status = str((member.get("status") or {}).get("title") or "статус не указан")[:80]
        lines.append(f"• {title}: остаток {balance}; {status}. Текущая цена типа: {display_amount(kind.get('cost'))}.")
    if not members:
        lines.append("Абонементов не найдено.")
    lines.append("Сертификаты:")
    for index, card in enumerate(cards[:20], 1):
        title = str((card.get("type") or {}).get("title") or "Сертификат")[:120]
        status = str((card.get("status") or {}).get("title") or "статус не указан")[:80]
        lines.append(f"• {index}. {title}: остаток {display_amount(card.get('balance'))}; {status}.")
    if not cards:
        lines.append("Сертификатов не найдено.")
    if len(members) > 20 or len(cards) > 20:
        lines.append("Показаны первые 20 позиций каждого вида.")
    lines.append("Цена типа — текущая цена каталога, не сумма исторической покупки. Оплаты и списания не выполнялись.")
    return "\n".join(lines)
