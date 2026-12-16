"""Сверка долга выбранного абонемента и оставленного сертификата. Только GET."""
from decimal import Decimal, InvalidOperation
from datetime import datetime
from zoneinfo import ZoneInfo
import os

from visit_closing import digest, due, fail, integer
from loyalty_data import client_loyalty


# Branches the bot serves that are not in locations.json (unconnected report chats).
OTHER_BRANCHES = {1095098: 'Фуркат', 1188295: 'Айбек-Шахрисабз', 1270080: 'Самарканд 1', 1285968: 'Мирзо',
                  1285969: '1285969', 1313023: 'Минор', 1313025: 'Самарканд 3', 1344725: 'Чиланзар', 1349845: 'Сергели'}


def branch_title(location_id):
    from locations import LOCATIONS, short_title
    return short_title(location_id) if location_id in LOCATIONS else OTHER_BRANCHES.get(location_id, str(location_id))


async def selling_branch(alt, transaction_id):
    """Find the branch whose goods document holds this membership sale (read-only)."""
    from locations import LOCATIONS
    from altegio import AltegioError
    for location in sorted(set(LOCATIONS) | set(OTHER_BRANCHES)):
        if location == alt.location_id:
            continue
        try:
            data = (await type(alt)(location_id=location)._request(
                "GET", f"/storage_operations/goods_transactions/{location}/{transaction_id}"))["data"]
        except AltegioError:
            continue
        if isinstance(data, dict) and data.get("id") == transaction_id:
            return location
    return None


async def membership_transaction(alt, transaction_id):
    """Goods transaction of a membership sale in this branch.

    Altegio answers 403 when the membership was sold in another branch (14.12:
    Нигина, Рихси, Альбина, Александра). Instead of «проверьте ключи» say where it
    was sold: its debt is paid in that branch's purchase document.
    """
    from altegio import AltegioError
    try:
        return (await alt._request("GET", f"/storage_operations/goods_transactions/{alt.location_id}/{transaction_id}"))["data"]
    except AltegioError as exc:
        if "не разрешил доступ" not in str(exc):
            raise
    try:
        home = await selling_branch(alt, transaction_id)
    except Exception:
        home = None
    where = f"в филиале «{branch_title(home)}»" if home else "в другом филиале"
    fail(f"Абонемент клиента продан {where}. Долг по нему гасится в документе покупки того филиала; "
         "автоматически бот это не проводит. Ничего не изменено.")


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


async def financial_context(alt, raw, membership_id, reported_debt, reported_prepayment, *, read_prepayment=False, certificate_ids=None, prepayment_is_snapshot=False):
    from closing_policy import COMMENT_MINIMUM, meaningful_prepayment
    if not prepayment_is_snapshot:
        reported_prepayment=meaningful_prepayment(reported_prepayment)
    result = {"debt": 0, "prepayment": None, "membership": membership_id, "reported_debt": reported_debt}
    if membership_id is None and reported_debt is None and reported_prepayment is None and not read_prepayment:
        return result
    loyalty = await client_loyalty(alt, (raw.get("client") or {}).get("id"))
    memberships = loyalty["abonements"]
    if membership_id is None and reported_debt is not None:
        if len(memberships) == 1:
            membership_id = integer(memberships[0]["id"], positive=True)
            result["membership"] = membership_id
        elif memberships or reported_debt:
            fail("Для сверки долга нужно однозначно выбрать абонемент клиента.")
    linked_certificates = set()
    if membership_id is not None:
        selected = [member for member in memberships if member.get("id") == membership_id]
        if not selected:
            # The last redemption can hide the exact member from the default
            # active list. Read its documented 'wasted' status; never reactivate it.
            exhausted=await client_loyalty(alt,(raw.get('client') or {}).get('id'),membership_statuses=['wasted'])
            selected=[m for m in exhausted['abonements'] if m.get('id')==membership_id
                      and (m.get('status') or {}).get('slug')=='wasted'
                      and integer(m.get('united_balance',m.get('united_balance_services_count')))==0
                      and (m.get('type') or {}).get('is_united_balance') is True]
            if selected:memberships=memberships+selected
        if len(selected) != 1:
            fail("Не найден выбранный абонемент в карточке клиента.")
        if not selected[0].get("goods_transaction_id"):
            fail("У выбранного абонемента нет связанного документа покупки. Долг нужно проверить вручную.")
        transaction_id = integer(selected[0]["goods_transaction_id"], positive=True)
        transaction = await membership_transaction(alt, transaction_id)
        if transaction.get("id") != transaction_id or transaction.get("deleted") or transaction.get("company_id", transaction.get("location_id")) != alt.location_id or transaction.get("client_id") != raw["client"]["id"]:
            fail("Не удалось проверить принадлежность покупки абонемента клиенту и филиалу.")
        document_id = integer(transaction.get("document_id"), positive=True)
        sale = (await alt._request("GET", f"/locations/{alt.location_id}/sale/{document_id}",
                                   params=[("include[]", field) for field in ("state", "state.items", "state.payment_transactions", "state.loyalty_transactions", "payment_methods")]))["data"]
        debt, linked_certificates = item_debt(sale, transaction_id)
        result.update(debt=debt, purchase_document=document_id, purchase_item=transaction_id,
                      purchase_state=digest(sale["state"]))
    # Exact verified debt of this sale item wins over a rounded/missing report value.
    if reported_prepayment is not None or read_prepayment:
        certificates = loyalty["certificates"]
        positive = [card for card in certificates if amount(card.get("balance")) > 0]
        if certificate_ids is not None:
            positive=[card for card in positive if card.get('id') in certificate_ids]
            result['certificate_ids']=sorted(certificate_ids)
        elif len(memberships) > 1:
            if membership_id is None or not linked_certificates:
                if not read_prepayment or reported_prepayment:
                    fail("У клиента несколько абонементов, а сертификат нельзя связать с выбранным. Уточните сертификат; общий остаток не использую.")
            positive = [card for card in positive if card.get("id") in linked_certificates]
        now = datetime.now(ZoneInfo(os.getenv("BUSINESS_TIMEZONE", "Asia/Qyzylorda"))).replace(tzinfo=None)
        if any(card.get("expiration_date") and datetime.fromisoformat(card["expiration_date"]).replace(tzinfo=None) <= now for card in positive):
            fail("Среди остатков есть просроченный сертификат. Проверьте предоплату вручную.")
        balance = integer(sum((amount(card["balance"]) for card in positive), Decimal(0)))
        display_balance=integer(sum((amount(card['balance']) for card in positive if amount(card['balance'])>=COMMENT_MINIMUM),Decimal(0)))
        expected_balance=balance if prepayment_is_snapshot else display_balance
        if reported_prepayment is not None and expected_balance != reported_prepayment:
            fail(f"Предоплата в отчёте {reported_prepayment}, а проверенный остаток сертификатов в Altegio {expected_balance}. Уточните сумму; ничего не списано.")
        result['display_prepayment']=display_balance
        result.update(prepayment=balance, certificates=sorted([{"id": integer(card["id"], positive=True), "balance": format(amount(card["balance"]).normalize(), "f")} for card in positive], key=lambda card: card["id"]))
    return result
