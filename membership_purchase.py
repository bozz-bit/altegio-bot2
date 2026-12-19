"""Новый абонемент: проверка каталога и плана продажи в текущем визите.

Старые отдельные продажи ниже используются только для ручного восстановления.

Все запросы до подтверждения — GET. Неизвестный результат POST не повторяется.
Коды лояльности живут только в оперативном контексте, не в плане или журнале.
"""
import asyncio
import copy
import re
from datetime import datetime
from zoneinfo import ZoneInfo
import os

from loyalty_data import client_loyalty
from financial_context import item_debt
from visit_closing import digest, due, fail, integer, normalized, state_fingerprint
from price_book import approved, identity as price_identity


def title_key(value):
    value = re.sub(r"^(?:абонемент|абнемент)\s+", "", normalized(value))
    return re.sub(r"комплекс\s*(\d+)", r"комплекс \1", value)


def matches_type(kind, title, total):
    name, wanted = title_key(kind.get("title", "")), title_key(title)
    wanted_identity = price_identity(wanted)
    if wanted_identity and wanted_identity[0] == "zone" and re.fullmatch(r"(?:зона\s*)?(?:xl|хл|хl|xл|s|с|m|м|l|л)", wanted):
        return price_identity(name) == wanted_identity and (total is None or kind.get("united_balance_services_count") == total)
    return (name == wanted or bool(re.match(re.escape(wanted) + r"\s*[хx×]\s*\d+\b", name))) and (total is None or kind.get("united_balance_services_count") == total)


def verify_sale_date(document, appt):
    value = document.get("create_date") or document.get("date_created")
    try:
        actual = datetime.fromisoformat(value).date()
    except (ValueError, TypeError):
        fail("Altegio не вернул дату продажи абонемента. Оплаты не начинаю.")
    if actual != appt.dt.date():
        fail("Дата продажи абонемента не совпала с датой визита. Оплаты не начинаю.")


def certificate_valid(card):
    now = datetime.now(ZoneInfo(os.getenv("BUSINESS_TIMEZONE", "Asia/Qyzylorda"))).replace(tzinfo=None)
    expiration = card.get("expiration_date")
    status = card.get("status") or {}
    return (integer(card.get("balance")) > 0 and
            (status.get("slug") == "active" or status.get("id", card.get("status_id")) == 2) and
            (not expiration or datetime.fromisoformat(expiration).replace(tzinfo=None) > now) and
            (card.get("type") or {}).get("item_type_id") in (0, 2, 4))


def potentially_redeemable(members):
    # Never treat a missing status or a zero unified counter as proof of exhaustion.
    return [m for m in members if (m.get('status') or {}).get('slug') not in ('wasted', 'expired')]


def loyalty_stamp(data):
    # Не сохраняем контакты, номера сертификатов и свободный текст карточек.
    return digest({key: sorted(rows, key=lambda row: row["id"]) for key, rows in data.items() if key in ("abonements", "certificates")})


async def catalog(alt, *, include_unapproved=False):
    kinds = []
    for page in range(1, 101):
        rows = (await alt._request("GET", f"/locations/{alt.location_id}/loyalty/membership_types/search",
                                   params={"page": page, "page_size": 100}))["data"]
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            fail("Не удалось прочитать прайс абонементов Altegio.")
        kinds.extend(rows)
        if len(rows) < 100:
            break
    else:
        fail("Прайс абонементов загружен не полностью.")
    if len({integer(k.get('id'), positive=True) for k in kinds}) != len(kinds):
        fail("Прайс абонементов содержит повторяющиеся позиции.")
    return kinds if include_unapproved else [kind for kind in kinds if approved(kind)]


async def products_catalog(alt):
    products = []
    for page in range(1, 101):
        rows = (await alt._request("GET", f"/locations/{alt.location_id}/products", params={"page": page, "count": 100}))["data"]
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            fail("Не удалось загрузить товары абонементов.")
        products.extend(rows)
        if len(rows) < 100:
            break
    else:
        fail("Каталог товаров загружен не полностью.")
    if len({integer(p.get('good_id'), positive=True) for p in products}) != len(products):
        fail("Каталог товаров содержит повторяющиеся позиции.")
    return products


def verified_opening_exception(spec, appt, kind, price, paid):
    """An individual approval must match this exact visit and purchase."""
    value = spec.get('opening_payment_override')
    if value is None:
        return None
    numbers = ('location', 'appointment', 'client', 'type', 'price', 'paid')
    if (not isinstance(value, dict) or set(value) != {*numbers, 'visit_date', 'approval'}
            or any(type(value[k]) is not int or value[k] <= 0 for k in numbers)
            or not isinstance(value['approval'], str) or not 10 <= len(value['approval']) <= 200
            or tuple(value[k] for k in numbers) != (appt.location_id, appt.id, appt.client_id, kind['id'], price, paid)
            or value['visit_date'] != appt.dt.date().isoformat()):
        fail('Разовое разрешение открыть абонемент относится к другому визиту, типу, цене или оплате.')
    return dict(value)


async def purchase_offer(alt, appt, spec, loyalty):
    override = spec.get('price_override')
    if override and (set(override) != {'type','expected_price','price'} or
                     any(type(v) is not int or v <= 0 for v in override.values())):
        fail('Не подтверждена разовая цена покупки абонемента.')
    kinds, products, storages, accounts = await asyncio.gather(
        catalog(alt), products_catalog(alt),
        alt._request("GET", f"/storages/{alt.location_id}"), alt._request("GET", f"/accounts/{alt.location_id}"))
    if any(not isinstance(result.get("data"), list) for result in (storages, accounts)):
        fail("Не получены товары, склад или кассы для продажи абонемента.")
    stores = [row for row in storages["data"] if row.get("for_sale") == 1]
    if len(stores) != 1:
        fail("Для продажи нужен единственный склад товаров. Уточните склад в настройках филиала.")
    forced_session = spec.get('nothing_to_redeem') is True
    members = loyalty['abonements']
    if forced_session:
        members = potentially_redeemable(members)
    valid_cards = [card for card in loyalty["certificates"] if certificate_valid(card)]
    cash_total = sum(integer(row["amount"], positive=True) for row in spec["payments"])
    offers = []
    source_title = spec["title"] or (appt.services[0]["name"] if len(appt.services) == 1 else "")
    candidates = [kind for kind in kinds if source_title and matches_type(kind, source_title, spec["total"])]
    if not candidates and not spec["title"] and spec["price"] is not None:
        candidates = [kind for kind in kinds if spec["total"] is None or kind.get("united_balance_services_count") == spec["total"]]
    for kind in candidates:
        if kind.get("is_archived") or kind.get("is_united_balance") is not True or kind.get("is_united_balance_unlimited") is not False:
            continue
        catalog_price = integer(kind.get("cost"), positive=True)
        price = catalog_price
        if override:
            if kind['id'] != override['type'] or catalog_price != override['expected_price']:
                continue
            price = override['price']
        from closing_policy import PRICE_ROUNDING
        # Masters round the price (1 706 000 for 1 706 100): the price book wins, the difference stays in the debt.
        if spec["price"] is not None and price != spec["price"] and (override or abs(price - spec["price"]) >= PRICE_ROUNDING):
            continue
        goods = [row for row in products if str(row.get("loyalty_abonement_type_id")) == str(kind["id"])
                 and not row.get("deleted") and not row.get("is_archived") and integer(row.get("cost")) == catalog_price]
        if len(goods) != 1:
            continue
        whole = sum(integer(card["balance"]) for card in valid_cards)
        if spec["debt"] is not None:
            gap = price - cash_total - spec["debt"]
            if not any(integer(card["balance"]) == gap for card in valid_cards) and not (len(valid_cards) > 1 and whole == gap and not members):
                # The reported debt was computed from a rounded price: snap to the one certificate within rounding.
                near = [card for card in valid_cards if abs(integer(card["balance"]) - gap) < PRICE_ROUNDING]
                if len(near) == 1:
                    gap = integer(near[0]["balance"])
                elif not near and abs(gap) < PRICE_ROUNDING:
                    gap = 0
        elif spec["certificate"] is not None:
            gap = spec["certificate"]
        elif not valid_cards:
            gap = 0
        elif len(valid_cards) == 1 and not members:
            gap = integer(valid_cards[0]["balance"])
            if spec.get("prepayment_left") is not None:
                gap -= spec["prepayment_left"]
        elif not members and spec.get("prepayment_left") is None:
            # Owner 16.12.2026: no membership yet, every valid certificate is this client's prepayment for it.
            gap = whole
        else:
            continue  # Нельзя распределять чужой сертификат/общий долг между абонементами.
        debt = price - cash_total - gap
        if gap < 0 or debt < 0 or (spec["certificate"] is not None and gap != spec["certificate"]):
            continue
        explicit_partial = spec["certificate"] is not None or spec.get("prepayment_left") is not None
        cards = [None] if gap == 0 else [card for card in valid_cards if integer(card["balance"]) == gap or
                    (explicit_partial and integer(card["balance"]) >= gap and (card.get("type") or {}).get("is_multi") is True)]
        if not cards and len(valid_cards) > 1 and whole == gap and not members:
            # Several whole prepayment certificates together: each is spent in full.
            ordered = sorted(valid_cards, key=lambda card: card["id"])
            offers.append((kind, goods[0], price, ordered[0], integer(ordered[0]["balance"]), debt, ordered[1:]))
        for card in cards:
            offers.append((kind, goods[0], price, card, gap, debt, []))
    if len(offers) != 1:
        fail("Не найден единственный абонемент из прайса, для которого цена = сегодняшняя оплата + сертификат + долг. Уточните название/число сеансов, цену или сумму сертификата; ничего не изменено.")
    kind, product, price, card, gap, debt, extra_cards = offers[0]
    paid_by_cards = gap + sum(integer(c["balance"]) for c in extra_cards)
    from closing_policy import opening_payment_enough,minimum_opening_payment,OPENING_FRACTION
    opening_exception = verified_opening_exception(spec, appt, kind, price, cash_total+paid_by_cards)
    if forced_session and (members or spec.get('replaces') or spec.get('no_session')
                           or not spec.get('title') or not spec.get('total')
                           or cash_total + paid_by_cards <= 0
                           or paid_by_cards != sum(integer(c['balance']) for c in valid_cards)):
        fail('Не подтверждено отсутствие абонемента или сумма всех предоплат. Нужна сверка.')
    if not opening_payment_enough(price,cash_total+paid_by_cards) and opening_exception is None and not forced_session:
        fail(f'Оплачено {cash_total+paid_by_cards}, а для открытия абонемента нужно минимум {minimum_opening_payment(price)} ({OPENING_FRACTION} цены {price}). До этого предоплата оформляется сертификатом; новый абонемент не создан.')
    # The old membership whose last session is used in this visit is being replaced, not duplicated.
    if any((row.get("type") or {}).get("id") == kind["id"] and row.get("id") != spec.get("replaces") for row in members):
        fail("У клиента уже есть такой абонемент. Повторно продавать его нельзя: уточните, нужна ли доплата за существующий.")
    detail = (await alt._request("GET", f"/chains/{integer(kind['salon_group_id'], positive=True)}/loyalty/membership_types/{kind['id']}"))["data"]
    if not isinstance(detail, dict) or any(detail.get(key) != kind.get(key) for key in ("id", "cost", "is_united_balance", "is_united_balance_unlimited", "united_balance_services_count")) or detail.get("is_archived"):
        fail("Прайс абонемента изменился во время проверки.")
    if alt.location_id not in detail.get("attached_salon_ids", []):
        fail("Абонемент не привязан к выбранному филиалу.")
    links = (detail.get("balance_container") or {}).get("links", [])
    services = {integer(row["service"]["id"], positive=True) for row in links if isinstance(row.get("service"), dict) and row["service"].get("is_category") is False}
    # Opened without a session today (owner 15.12.2026): the visit's own service is not paid by it.
    if not spec.get("no_session") and (len(appt.services) != 1 or appt.services[0]["id"] not in services):
        fail("Прайс не подтверждает покрытие текущей услуги новым абонементом. Нужна проверка услуги.")
    payments = []
    for payment in spec["payments"]:
        slug = "cash" if payment["method"] == "cash" else "cashless"
        choices = [row for row in accounts["data"] if row.get("type_slug") == slug and not row.get("is_acquiring")]
        if len(choices) != 1:
            fail("Не найдена единственная касса для оплаты покупки абонемента.")
        payments.append({"amount": payment["amount"], "method": {"slug": "account", "account_id": integer(choices[0]["id"], positive=True)}, "cash": slug == "cash"})
    if any(c and not str(c.get("number") or "").strip() for c in [card, *extra_cards]):
        fail("Altegio не вернул код сертификата для детализированной оплаты.")
    offer = {"type": kind["id"], "title": kind["title"], "product": integer(product.get("good_id"), positive=True),
             "price": price, "total": integer(kind.get("united_balance_services_count"), positive=True), "unit": integer(product.get("unit_id"), positive=True),
             "storage": integer(stores[0]["id"], positive=True), "debt": debt,
             "sale_date": appt.dt.strftime("%Y-%m-%d %H:%M:%S"),
             "certificate": None if card is None else {"id": card["id"], "amount": gap, "before": integer(card["balance"]),
                                                     "goods_transaction": card.get("goods_transaction_id")},
             "payments": payments, "loyalty": loyalty_stamp(loyalty), "type_state": digest(detail)}
    if extra_cards:
        offer["extra_certificates"] = [{"id": c["id"], "amount": integer(c["balance"]), "before": integer(c["balance"]),
                                        "number": str(c.get("number") or ""), "goods_transaction": c.get("goods_transaction_id")} for c in extra_cards]
    if override:
        offer['price_override'] = dict(override)
    if opening_exception is not None:
        offer['opening_payment_override'] = opening_exception
    bonus = spec.get('bonus_visits', 0)
    from business_policy import PARAMETERS
    if type(bonus) is not int or not 0 <= bonus <= PARAMETERS['automatic_bonus_visits']:
        fail('Не подтверждено число бонусных сеансов новой покупки.')
    if bonus:
        offer.update(nominal_total=offer['total'], bonus_visits=bonus,
                     chain=integer(kind['salon_group_id'], positive=True), total=offer['total']+bonus)
    return offer, card


async def prepare_purchase(alt, appt, plan, *, preview):
    from visit_closing import VisitClosing
    alt._purchase = None
    # Общие проверки исходного визита и полной длительности следующего окна.
    prepared = await VisitClosing.prepare_execution(alt, appt, plan, preview=True, _purchase_checks_only=True)
    loyalty = await client_loyalty(alt, appt.client_id)
    offer, card = await purchase_offer(alt, appt, plan.membership_purchase, loyalty)
    if plan.reported_prepayment is not None:
        from closing_policy import meaningful_prepayment
        spent={u['id']:u['amount'] for u in [offer['certificate'] or {}, *offer.get('extra_certificates',[])] if u}
        after_balance=sum(meaningful_prepayment(integer(c['balance'])-spent.get(c['id'],0)) or 0
                          for c in loyalty['certificates'] if certificate_valid(c))
        if after_balance != plan.reported_prepayment:
            fail("Остаток сертификатов после покупки не совпадёт с предоплатой из отчёта.")
    quote = dict(prepared.quote, version=3, purchase=offer)
    if not preview and quote != plan.execution_quote:
        fail("После подтверждения изменились цена, сертификат, касса, визит или следующее окно. Сформируйте новый план; ничего не изменено.")
    prepared.quote = quote
    from closing_policy import debt_suffix
    comment = "ост {balance}" + debt_suffix(offer['debt'])
    if plan.reported_prepayment:
        comment += f" пред {plan.reported_prepayment}"
    next_step = next((s for s in plan.steps if s.kind=='create_next'),None)
    if next_step and preview:
        next_step.args["comment_template"] = comment
        next_step.text = next_step.text.split("; комментарий:")[0] + "; комментарий: " + comment
    elif next_step and next_step.args["comment_template"] != comment:
        fail("Комментарий следующей записи отличается от проверенных остатков и долга.")
    prepared.summary = [f"Дата продажи абонемента: {appt.dt:%d.%m.%Y} — дата визита.",
                        f"Новый абонемент из прайса Altegio: {offer['title']}. Цена: {offer['price']:,}.".replace(",", " "),
                        f"Сертификат в оплату покупки: {(offer['certificate'] or {}).get('amount', 0)+sum(c['amount'] for c in offer.get('extra_certificates',[])):,}.".replace(",", " "),
                        f"Сегодня получено: {sum(p['amount'] for p in offer['payments']):,}. Долг после оплаты: {offer['debt']:,}.".replace(",", " "),
                        f"После первого сеанса: ост {offer['total'] - 1}/{offer['total']}.", *prepared.summary]
    alt._purchase = {"plan": plan, "appt": appt, "offer": offer, "card_number": str((card or {}).get("number") or ""),
                     "base": copy.deepcopy(alt._closing), "prepared": prepared,
                     "initial_loyalty": loyalty, "document": None, "item": None, "member": None,
                     "sale": None, "paid_certificate": False, "paid_accounts": 0, "code": None}
    return prepared


def context(alt, appt):
    ctx = getattr(alt, "_purchase", None)
    if not ctx or ctx["appt"].id != appt.id or ctx["appt"].client_id != appt.client_id:
        fail("Не подготовлена покупка абонемента для этого клиента.")
    return ctx


async def unchanged_visit(alt, ctx):
    alt._closing = ctx["base"]
    await alt._unchanged(allowed_attendance=(2,))


async def document(alt, appt):
    ctx = context(alt, appt)
    if ctx["document"]:
        fail("Документ продажи уже создан; повтор запрещён.")
    await unchanged_visit(alt, ctx)
    offer, _ = await purchase_offer(alt, appt, ctx["plan"].membership_purchase, await client_loyalty(alt, appt.client_id))
    if offer != ctx["offer"]:
        fail("Цена или остатки изменились непосредственно перед продажей. Ничего не создано.")
    result = (await alt._request("GET", f"/loyalty/generate_code/{alt.location_id}/{offer['product']}"))["data"]
    code = str(result.get("code") or "").strip() if isinstance(result, dict) else ""
    if not code or len(code) > 200:
        fail("Не удалось получить уникальный код нового абонемента.")
    ctx["code"] = code
    created = (await alt._request("POST", f"/storage_operations/documents/{alt.location_id}", json={
        "type_id": 1, "storage_id": offer["storage"], "create_date": appt.dt.strftime("%Y-%m-%d %H:%M:%S"),
        "comment": f"lalaser-membership-{alt.location_id}-{appt.id}"}))["data"]
    identity = integer(created.get("id"), positive=True)
    ctx["document"] = identity
    alt.last_result = {"document": identity}
    verified = (await alt._request("GET", f"/storage_operations/documents/{alt.location_id}/{identity}"))["data"]
    if any(verified.get(key) != value for key, value in {"id": identity, "type_id": 1, "company_id": alt.location_id, "storage_id": offer["storage"]}.items()):
        fail("Созданный документ продажи не подтверждён. Повтор запрещён.")
    verify_sale_date(verified, appt)


async def validate_purchase_sale(alt, ctx):
    sale = await alt._sale(ctx["document"])
    items = sale["state"]["items"]
    if len(items) != 1 or items[0].get("id") != ctx["item"] or items[0].get("good_id", items[0].get("product_id")) != ctx["offer"]["product"] or integer(items[0].get("cost_to_pay_total")) != ctx["offer"]["price"]:
        fail("Состав или цена документа нового абонемента изменились.")
    return sale


async def sell(alt, appt):
    ctx = context(alt, appt)
    if not ctx["document"] or ctx["item"]:
        fail("Нарушен порядок создания нового абонемента.")
    await unchanged_visit(alt, ctx)
    offer = ctx["offer"]
    if loyalty_stamp(await client_loyalty(alt, appt.client_id)) != offer["loyalty"]:
        fail("Лояльность клиента изменилась до продажи абонемента.")
    created = (await alt._request("POST", f"/storage_operations/goods_transactions/{alt.location_id}", json={
        "document_id": ctx["document"], "product_id": offer["product"], "amount": 1,
        "cost_per_unit": offer["price"], "cost": offer["price"], "discount": 0,
        "unit_id": offer["unit"], "team_member_id": appt.team_member_id, "client_id": appt.client_id,
        "paid": False, "good_special_number": ctx["code"]}))["data"]
    identity = integer(created.get("id"), positive=True)
    ctx["item"] = identity
    alt.last_result = {"document": ctx["document"], "item": identity}
    await verify_created_membership(alt, appt, ctx)


async def verify_created_membership(alt, appt, ctx, *, certificate_transactions=None):
    identity, offer = ctx["item"], ctx["offer"]
    transaction = (await alt._request("GET", f"/storage_operations/goods_transactions/{alt.location_id}/{identity}"))["data"]
    expected = {"id": identity, "document_id": ctx["document"], "company_id": alt.location_id, "client_id": appt.client_id,
                "good_id": offer["product"], "master_id": appt.team_member_id, "type_id": 1, "storage_id": offer["storage"]}
    quantity = transaction.get("amount")
    # Реальный API отдаёт положительное количество; старый пример OpenAPI — отрицательное.
    # Направление доказывают тип продажи, её документ, склад и точная стоимость.
    if (any(transaction.get(key) != value for key, value in expected.items()) or transaction.get("deleted")
            or integer(transaction.get("cost")) != offer["price"] or isinstance(quantity, bool)
            or quantity not in (1, -1)):
        fail("Принадлежность или сумма продажи нового абонемента не подтверждены.")
    sale = await validate_purchase_sale(alt, ctx)
    rows = sale["state"]["loyalty_transactions"]
    if sale["state"]["payment_transactions"]:
        fail("Новая покупка уже содержит денежные оплаты. Нужна отдельная сверка.")
    if certificate_transactions is None:
        if rows or due(sale) != offer["price"]:
            fail("Новая покупка содержит неожиданные оплаты. Повтор запрещён.")
    else:
        certificate = offer["certificate"]
        if (not certificate or not rows or {row["id"] for row in rows} != set(certificate_transactions)
                or any(row.get("type_id") != 8 or row.get("status_id", 1) != 1 or row.get("loyalty_certificate_id") != certificate["id"]
                       or row.get("document_id") != ctx["document"] or row.get("sale_item_id") not in (None, 0, identity) for row in rows)
                or sum(integer(row.get("amount"), positive=True) for row in rows) != certificate["amount"]
                or due(sale) != offer["price"] - certificate["amount"]):
            fail("Проводка уже применённого сертификата не совпала с подтверждением и журналом.")
    loyalty = await client_loyalty(alt, appt.client_id)
    members = [m for m in loyalty["abonements"] if m.get("goods_transaction_id") == identity and (m.get("type") or {}).get("id") == offer["type"]]
    before_ids = {m["id"] for m in ctx["initial_loyalty"]["abonements"]}
    if len(members) != 1 or {m["id"] for m in loyalty["abonements"]} != before_ids | {members[0]["id"]}:
        fail("Не подтверждён единственный новый абонемент клиента.")
    member = members[0]
    # В сводке API remaining называется united_balance_services_count.
    remaining = member.get("united_balance", member.get("united_balance_services_count"))
    if integer(remaining) != offer["total"] or str(member.get("number")) != ctx["code"] or member.get("is_frozen"):
        fail("Не подтверждены код и начальный остаток нового абонемента.")
    ctx.update(member=member["id"], sale=sale)
    alt.last_result = {"document": ctx["document"], "item": identity, "membership": member["id"]}


async def pay(alt, appt, *, certificate=False, args=None):
    ctx = context(alt, appt)
    if ctx["offer"].get("extra_certificates"):
        fail("Покупка с несколькими сертификатами проводится только в карточке визита.")
    if not ctx["member"]:
        fail("Новый абонемент ещё не подтверждён.")
    offer = ctx["offer"]
    if certificate:
        if ctx["paid_certificate"]:
            fail("Повторная оплата сертификатом запрещена.")
        if not offer["certificate"]:
            ctx["paid_certificate"] = True
            return
        source = offer["certificate"]
        payment = {"method": {"slug": "loyalty_certificate", "loyalty_certificate_id": source["id"]},
                   "amount": source["amount"], "number": ctx["card_number"]}
    else:
        if not ctx["paid_certificate"] or ctx["paid_accounts"] >= len(offer["payments"]):
            fail("Нарушен порядок детализированных оплат абонемента.")
        source = offer["payments"][ctx["paid_accounts"]]
        if args != ctx["plan"].membership_purchase["payments"][ctx["paid_accounts"]]:
            fail("Оплата не совпадает с подтверждённым отчётом.")
        payment = {"method": source["method"], "amount": source["amount"]}
    await unchanged_visit(alt, ctx)
    before = await validate_purchase_sale(alt, ctx)
    if state_fingerprint(before) != state_fingerprint(ctx["sale"]):
        fail("Документ покупки изменился до оплаты.")
    options = [m for m in before["payment_methods"] if m.get("is_applicable") is True and all(m.get(k) == v for k, v in payment["method"].items())]
    if len(options) != 1 or integer(options[0].get("applicable_amount")) < payment["amount"] or (options[0].get("is_partial_allowed") is False and integer(options[0].get("applicable_amount")) != payment["amount"]):
        fail("Выбранный способ детализированной оплаты больше недоступен.")
    if not certificate and (options[0].get("account") or {}).get("is_cash") is not source["cash"]:
        fail("Касса оплаты покупки изменилась.")
    if certificate:
        cards = (await client_loyalty(alt, appt.client_id))["certificates"]
        matches = [c for c in cards if c["id"] == source["id"]]
        if len(matches) != 1 or not certificate_valid(matches[0]) or integer(matches[0]["balance"]) != source["before"] or str(matches[0].get("number") or "") != ctx["card_number"]:
            fail("Остаток или код сертификата изменился до оплаты.")
    await alt._request("POST", f"/locations/{alt.location_id}/sale/{ctx['document']}/payment", json={"payment": payment})
    after = await validate_purchase_sale(alt, ctx)
    key = "loyalty_transactions" if certificate else "payment_transactions"
    other = "payment_transactions" if certificate else "loyalty_transactions"
    old = {r["id"]: r for r in before["state"][key]}
    new = {r["id"]: r for r in after["state"][key]}
    added = [r for identity, r in new.items() if identity not in old]
    alt.last_result = {"document": ctx["document"], "transaction_ids": [r["id"] for r in added]}
    if not added or any(new.get(identity) != row for identity, row in old.items()) or before["state"][other] != after["state"][other] or due(after) != due(before) - payment["amount"]:
        fail("Оплата покупки не подтверждена чтением. Повтор запрещён.")
    identity_key = "loyalty_certificate_id" if certificate else "account_id"
    expected_id = payment["method"][identity_key]
    if any(row.get(identity_key) != expected_id or row.get("document_id") != ctx["document"] or row.get("sale_item_id") not in (None, 0, ctx["item"]) or (certificate and row.get("type_id") != 8) for row in added) or sum(integer(row.get("amount"), positive=True) for row in added) != payment["amount"]:
        fail("Сумма или источник оплаты покупки не подтверждены.")
    if certificate:
        cards = (await client_loyalty(alt, appt.client_id))["certificates"]
        matching = [c for c in cards if c["id"] == source["id"]]
        if not matching and source["before"] == source["amount"]:
            # Сводка без фильтра скрывает погашенные сертификаты. Отсутствие в
            # списке не принимаем за ноль: явно запрашиваем статус redeemed.
            redeemed = await client_loyalty(alt, appt.client_id, certificate_statuses=["redeemed"])
            matching = [c for c in redeemed["certificates"] if c["id"] == source["id"] and (c.get("status") or {}).get("slug") == "redeemed"]
        if len(matching) != 1 or integer(matching[0]["balance"]) != source["before"] - source["amount"]:
            fail("Не подтверждено уменьшение остатка сертификата на точную сумму.")
        ctx["paid_certificate"] = True
    else:
        ctx["paid_accounts"] += 1
    ctx["sale"] = after


async def prepare_redemption(alt, appt):
    from rules import Step
    from visit_closing import VisitClosing
    ctx = context(alt, appt)
    if not ctx["paid_certificate"] or ctx["paid_accounts"] != len(ctx["offer"]["payments"]):
        fail("Оплата покупки ещё не завершена.")
    sale = await validate_purchase_sale(alt, ctx)
    debt, _ = item_debt(sale, ctx["item"])
    if debt != ctx["offer"]["debt"] or state_fingerprint(sale) != state_fingerprint(ctx["sale"]):
        fail("Долг после оплаты отличается от подтверждённого отчёта.")
    redemption = copy.deepcopy(ctx["plan"])
    redemption.membership_purchase = None
    redemption.reported_debt = ctx["offer"]["debt"]
    redemption.selected_membership_id = ctx["member"]
    redemption.execution_quote = None
    redemption.steps = [Step("pay_membership", "Первый сеанс"), *redemption.steps[-2:]]
    # Время уже показано пользователю: повторный поиск более раннего окна не нужен.
    redemption.steps[-1].args.pop("auto_time", None)
    prepared = await VisitClosing.prepare_execution(alt, appt, redemption, preview=True)
    frozen = ctx["prepared"].quote
    if any(prepared.quote.get(k) != frozen.get(k) for k in ("location", "appointment", "document", "source", "state", "due", "next")):
        fail("После покупки изменился текущий визит или следующее окно. Первый сеанс не списан.")
    payments = prepared.quote["payments"]
    if len(payments) != 1 or payments[0].get("method", {}).get("loyalty_abonement_id") != ctx["member"] or payments[0]["before"] != ctx["offer"]["total"]:
        fail("Altegio не подтвердил первый сеанс нового абонемента.")
    return prepared
