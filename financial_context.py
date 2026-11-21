"""Сверка долга выбранного абонемента и оставленного сертификата. Только GET."""
from decimal import Decimal, InvalidOperation
from datetime import datetime
from zoneinfo import ZoneInfo
import os

from visit_closing import digest, due, fail, integer


def amount(value):
    try:
        number = Decimal(str(value))
        if isinstance(value, bool) or not number.is_finite():
            raise ValueError
        return number
    except (InvalidOperation, ValueError):
        fail("Не удалось проверить сумму в документе покупки абонемента.")


def item_debt(sale, item_id):
    """Распределять оплату всего клиента между абонементами нельзя.

    Считаем только проводки указанной позиции и дополнительно сверяем сумму всех
    позиций с остатком документа, который вернул сервер.
    """
    state = sale.get("state", {})
    items = state.get("items")
    if not isinstance(items, list) or not items:
        fail("Не получен состав покупки абонемента.")
    balances = {integer(item["id"], positive=True): amount(item["cost_to_pay_total"]) for item in items}
    if len(balances) != len(items) or item_id not in balances:
        fail("Покупка не содержит однозначную позицию выбранного абонемента.")
    linked_certificates = set()
    for key in ("payment_transactions", "loyalty_transactions"):
        rows = state.get(key)
        if not isinstance(rows, list):
            fail("Не получен полный список оплат покупки абонемента.")
        for row in rows:
            target = row.get("sale_item_id")
            if not target and len(items) == 1:
                target = items[0]["id"]
            if target not in balances:
                fail("Оплату покупки нельзя однозначно отнести к конкретному абонементу.")
            balances[target] -= amount(row["amount"])
            if target == item_id and row.get("loyalty_certificate_id"):
                linked_certificates.add(integer(row["loyalty_certificate_id"], positive=True))
    if any(value < 0 for value in balances.values()) or sum(balances.values()) != due(sale):
        fail("Расчёт долга по позициям не совпал с документом Altegio. Нужна ручная проверка.")
    return integer(balances[item_id]), linked_certificates


async def financial_context(alt, raw, membership_id, reported_debt, reported_prepayment):
    result = {"debt": 0, "prepayment": None, "membership": membership_id, "reported_debt": reported_debt}
    if membership_id is None and reported_debt is None and reported_prepayment is None:
        return result
    phone = (raw.get("client") or {}).get("phone")
    if not phone:
        fail("В карточке нет телефона для проверки абонемента и сертификатов.")
    memberships = (await alt._request("GET", "/loyalty/memberships", params={"location_id": alt.location_id, "phone": phone}))["data"]
    if not isinstance(memberships, list):
        fail("Не удалось проверить абонементы клиента.")
    if membership_id is None and reported_debt is not None:
        if len(memberships) == 1:
            membership_id = integer(memberships[0]["id"], positive=True)
            result["membership"] = membership_id
        elif memberships or reported_debt:
            fail("Для сверки долга нужно однозначно выбрать абонемент клиента.")
    linked_certificates = set()
    if membership_id is not None:
        selected = [member for member in memberships if member.get("id") == membership_id]
        if len(selected) != 1:
            fail("Не найден выбранный абонемент в карточке клиента.")
        if not selected[0].get("goods_transaction_id"):
            fail("У выбранного абонемента нет связанного документа покупки. Долг нужно проверить вручную.")
        transaction_id = integer(selected[0]["goods_transaction_id"], positive=True)
        transaction = (await alt._request("GET", f"/storage_operations/goods_transactions/{alt.location_id}/{transaction_id}"))["data"]
        if transaction.get("id") != transaction_id or transaction.get("deleted") or transaction.get("company_id", transaction.get("location_id")) != alt.location_id or transaction.get("client_id") != raw["client"]["id"]:
            fail("Не удалось проверить принадлежность покупки абонемента клиенту и филиалу.")
        document_id = integer(transaction.get("document_id"), positive=True)
        sale = (await alt._request("GET", f"/locations/{alt.location_id}/sale/{document_id}",
                                   params=[("include[]", field) for field in ("state", "state.items", "state.payment_transactions", "state.loyalty_transactions", "payment_methods")]))["data"]
        debt, linked_certificates = item_debt(sale, transaction_id)
        result.update(debt=debt, purchase_document=document_id, purchase_item=transaction_id,
                      purchase_state=digest(sale["state"]))
    if reported_debt is not None and reported_debt != result["debt"]:
        fail(f"Долг в отчёте {reported_debt}, а по выбранному абонементу в Altegio {result['debt']}. Уточните сумму; ничего не списано.")
    if result["debt"] and reported_debt is None:
        fail(f"По выбранному абонементу в Altegio долг {result['debt']}. Укажите долг в отчёте для сверки.")
    if reported_prepayment is not None:
        certificates = (await alt._request("GET", "/loyalty/gift_cards", params={"location_id": alt.location_id, "phone": phone}))["data"]
        if not isinstance(certificates, list):
            fail("Не удалось прочитать остатки сертификатов.")
        positive = [card for card in certificates if amount(card.get("balance")) > 0]
        if len(memberships) > 1:
            if membership_id is None or not linked_certificates:
                fail("У клиента несколько абонементов, а сертификат нельзя связать с выбранным. Уточните сертификат; общий остаток не использую.")
            positive = [card for card in positive if card.get("id") in linked_certificates]
        now = datetime.now(ZoneInfo(os.getenv("BUSINESS_TIMEZONE", "Asia/Qyzylorda"))).replace(tzinfo=None)
        if any(card.get("expiration_date") and datetime.fromisoformat(card["expiration_date"]).replace(tzinfo=None) <= now for card in positive):
            fail("Среди остатков есть просроченный сертификат. Проверьте предоплату вручную.")
        balance = integer(sum((amount(card["balance"]) for card in positive), Decimal(0)))
        if balance != reported_prepayment:
            fail(f"Предоплата в отчёте {reported_prepayment}, а проверенный остаток сертификатов в Altegio {balance}. Уточните сумму; ничего не списано.")
        result.update(prepayment=balance, certificates=sorted([{"id": integer(card["id"], positive=True), "balance": format(amount(card["balance"]).normalize(), "f")} for card in positive], key=lambda card: card["id"]))
    return result
