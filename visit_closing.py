"""Реальные операции закрытия. Все ID берутся из чтения Altegio, не из ответа ИИ.

Документация: create_payment_with_loyalty_methods / get_sale_transaction,
update_appointment_attendance, create_appointment. Перезаписи целого визита нет.
"""
import asyncio
import hashlib
import json
import os
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo


def promo_next_title(promo):
    """Owner-approved regular service for the visit after a promo (2026-12-09)."""
    text = promo.casefold()
    if re.search(r'вс[её]\s*тело', text):
        return 'Комплекс 6'
    if re.search(r'ног|рук', text):
        return None  # larger promos: no approved mapping yet
    if 'подмыш' in text and 'бикини' in text:
        return 'Комплекс 2' if 'голен' in text else 'Комплекс 1'
    if 'бикини' in text:
        return 'Зона L'
    return None


def fail(message):
    from altegio import AltegioError
    raise AltegioError(message)


def integer(value, *, positive=False):
    try:
        number = Decimal(str(value))
        if isinstance(value, bool) or not number.is_finite() or number != number.to_integral_value() or number < (1 if positive else 0):
            raise ValueError
        return int(number)
    except (InvalidOperation, TypeError, ValueError):
        fail("Altegio вернул неподдерживаемую сумму или количество. Ничего автоматически не округляю.")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def normalized(value):
    return " ".join(value.casefold().replace("ё", "е").split())


def due(sale):
    # Кассы возвращают доступную к оплате сумму всего документа, включая ноль
    # после погашения. Не считаем сумму списания абонемента денежной выручкой.
    amounts = {integer(m["applicable_amount"]) for m in sale["payment_methods"]
               if m.get("slug") == "account" and m.get("is_applicable") is True}
    if len(amounts) != 1:
        fail("Не удалось однозначно проверить неоплаченный остаток визита.")
    return amounts.pop()


def approved_service_remainder(plan, current, items, amount_due):
    """A manually approved remainder bound to one unchanged service visit."""
    spec = plan.approved_service_debt
    if spec is None:
        return None
    required = {'location', 'appointment', 'client', 'visit_date', 'service_total', 'amount', 'approval'}
    if (not isinstance(spec, dict) or set(spec) != required
            or not isinstance(spec['approval'], str) or not 10 <= len(spec['approval']) <= 200):
        fail('Не подтверждено явное разрешение оставить долг за услугу.')
    if (spec['location'], spec['appointment'], spec['client'], spec['visit_date']) != (
            current.location_id, current.id, current.client_id, current.dt.date().isoformat()):
        fail('Разрешение оставить долг относится к другому визиту.')
    amount = integer(spec['amount'], positive=True)
    if (not current.client_id or integer(spec['service_total'], positive=True) != amount_due
            or amount >= amount_due or len(items) != 1 or len(current.services) != 1
            or plan.membership_purchase or plan.membership_topup or plan.membership_advance
            or plan.reported_debt is not None or plan.reported_prepayment is not None
            or any(s.kind not in ('pay_account', 'mark_attended', 'create_next') for s in plan.steps)):
        fail('Разрешённый долг допустим только для одной услуги с точно проверенной частичной оплатой.')
    return {'item': integer(items[0]['id'], positive=True), 'amount': amount, 'approval': spec['approval']}


def approved_free_service(plan, current, items, amount_due):
    spec=plan.approved_gift_service
    if spec is None:
        return None
    fields={'location','appointment','client','visit_date','service','approval'}
    if (not isinstance(spec,dict) or set(spec)!=fields or not isinstance(spec['approval'],str)
            or not 10<=len(spec['approval'])<=200
            or (spec['location'],spec['appointment'],spec['client'],spec['visit_date']) !=
               (current.location_id,current.id,current.client_id,current.dt.date().isoformat())
            or not current.client_id or len(items)!=1 or len(current.services)!=1
            or current.services[0]['id']!=spec['service'] or current.services[0]['price']!=0
            or items[0].get('service_id')!=spec['service'] or amount_due!=0
            or integer(items[0]['cost_to_pay_total'])!=0
            or plan.membership_purchase or plan.membership_topup
            or any(s.kind not in ('mark_attended','create_next') for s in plan.steps)):
        fail('Не подтверждено отдельное разрешение бесплатной услуги этого визита.')
    return dict(spec)


def state_fingerprint(sale):
    state = sale["state"]
    return digest({key: sorted(state[key], key=lambda row: integer(row["id"], positive=True))
                   for key in ("items", "payment_transactions", "loyalty_transactions")})


def guest_client(raw):
    """Контакты только в памяти и запросе Altegio; в котировку попадает лишь хеш."""
    client = raw.get("client") or {}
    name = " ".join(str(client.get(k) or "").strip() for k in ("name", "surname", "patronymic" )).strip()
    name = " ".join(name.split()) or str(client.get("display_name") or "").strip()
    if not name:
        fail("У записи без карточки отсутствует имя клиента. Укажите его в Altegio.")
    result = {"name": name}
    for key in ("phone", "email"):
        value = str(client.get(key) or "").strip()
        if value:
            result[key] = value
    return result


def guest_stamp(client):
    return digest({"name": normalized(client["name"]),
                   "phone": "".join(c for c in client.get("phone", "") if c.isdigit()),
                   "email": client.get("email", "").strip().casefold()})


def source_fingerprint(raw, *, guest=False):
    client_id = (raw.get("client") or {}).get("id")
    guest = guest or not client_id
    value = {"id": raw["id"], "location": raw.get("company_id", raw.get("location_id")), "client": 0 if guest else client_id,
                   "staff": raw.get("staff_id", raw.get("team_member_id")),
                   "date": raw.get("datetime") or raw.get("date"),
                   "comment": raw.get("comment", ""),
                   "duration": raw.get("seance_length"), "technical_break": raw.get("technical_break_duration"),
                   "services": [{k: s.get(k) for k in ("id", "cost", "manual_cost", "amount", "discount")}
                                for s in raw.get("services", [])]}
    if guest:
        value["guest"] = guest_stamp(guest_client(raw))
    return digest(value)


def membership_balance(member,*,effective_total=None):
    if member.get("is_frozen") or member.get("is_united_balance") is not True or member.get("is_united_balance_unlimited") is not False:
        fail("Для этого абонемента пока нельзя проверить остаток в формате «остаток/всего». Нужна ручная проверка.")
    remaining = integer(member.get("united_balance"))
    nominal = integer(member.get("type", {}).get("united_balance_services_count"), positive=True)
    from business_policy import PARAMETERS
    maximum=nominal+PARAMETERS['automatic_bonus_visits']
    total=integer(effective_total,positive=True) if effective_total is not None else max(nominal,remaining)
    if not nominal<=total<=maximum:
        fail('Бонусное количество сеансов превышает подтверждённое правило. Нужна сверка.')
    if remaining > total:
        fail("Остаток абонемента больше первоначального количества. Проверьте его вручную.")
    return remaining, total


def verify_membership_redemption(payment, sale, transactions, document_id, *, service_item=None, expected_remaining=0):
    """Один визит может породить use (9) и price recalculation (10).

    Число визитов проверяется по изменению баланса, а не по числу денежных строк.
    Коррекция обязана относиться к тому же документу, услуге и абонементу.
    """
    items = [service_item] if service_item is not None else sale["state"]["items"]
    if len(items) != 1 or sum(row.get("type_id") == 9 for row in transactions) != 1:
        fail("Не подтверждена единственная операция использования абонемента.")
    membership_id = payment["method"]["loyalty_abonement_id"]
    if any(row.get("loyalty_abonement_id") != membership_id or row.get("type_id") not in (9, 10)
           or row.get("status_id", 1) != 1 or row.get("document_id") != document_id
           or row.get("sale_item_id") != items[0]["id"] or row.get("sale_item_type") != "service" for row in transactions):
        fail("Не подтверждено списание выбранного абонемента и его пересчёт по этой услуге.")
    operations = {row.get("operation_id") for row in transactions}
    if len(operations) != 1:
        fail("Обнаружены разные операции списания абонемента. Требуется проверка.")
    try:
        amounts = [Decimal(str(row["amount"])) for row in transactions]
        if any(not amount.is_finite() for amount in amounts) or sum(amounts) != Decimal(payment["amount"]):
            raise ValueError
    except (InvalidOperation, KeyError, ValueError):
        fail("Сумма использования абонемента и пересчёта не совпала с суммой визита.")
    balances = {membership_balance(row.get("loyalty_abonement", {}),effective_total=payment['total']) for row in transactions}
    if balances != {(payment["before"] - 1, payment["total"])} or due(sale) != expected_remaining:
        fail("Не подтверждено списание ровно одного визита с абонемента.")
    return f"{payment['before'] - 1}/{payment['total']}"


def certificate_split(options, amount):
    """The only set of whole certificate balances that gives exactly the amount, or None."""
    from itertools import combinations
    cards = [o for o in options if integer(o.get('applicable_amount')) > 0]
    if len(cards) > 10:
        return None
    found = [list(c) for n in range(2, len(cards) + 1) for c in combinations(cards, n)
             if sum(integer(o.get('applicable_amount')) for o in c) == amount]
    return found[0] if len(found) == 1 else None


class VisitClosing:
    def _context_for(self, appt):
        context = getattr(self, "_closing", None)
        if not context:
            fail("Не выполнена подготовка визита.")
        expected = context["appointment"]
        if (appt.id, appt.client_id, appt.location_id) != (expected.id, expected.client_id, self.location_id):
            fail("Операция относится к другой записи, клиенту или филиалу.")
        return context

    async def _raw_record(self, appointment_id):
        return (await self._request("GET", f"/locations/{self.location_id}/appointments/{appointment_id}",
                                    params={"include_finance_transactions": 1, "include_loyalty_transactions": 1}))["data"]

    async def _single_visit(self, appointment_id):
        rows = (await self._request("GET", f"/locations/{self.location_id}/attendances/record_{appointment_id}/appointments", api_version=2))["data"]
        if not isinstance(rows, list) or len(rows) != 1 or str(rows[0].get("id")) != str(appointment_id):
            fail("У визита несколько связанных записей. Автоматическое закрытие такого визита пока запрещено.")

    async def _sale(self, document_id):
        sale = (await self._request("GET", f"/locations/{self.location_id}/sale/{document_id}",
                                   params=[("include[]", x) for x in ("state", "state.items", "state.loyalty_transactions", "state.payment_transactions", "state.deposit_holds", "payment_methods", "kkm_state")]))["data"]
        if not isinstance(sale, dict) or not isinstance(sale.get("payment_methods"), list):
            fail("Не удалось проверить способы оплаты визита.")
        state = sale.get("state", {})
        for key in ("items", "loyalty_transactions", "payment_transactions", "deposit_holds"):
            if not isinstance(state.get(key), list) or any(not isinstance(row, dict) for row in state[key]):
                fail("Altegio не вернул полный состав визита и оплат.")
            identities = [integer(row.get("id"), positive=True) for row in state[key]]
            if len(set(identities)) != len(identities):
                fail("Altegio вернул повторяющиеся позиции документа.")
        if state["deposit_holds"]:
            fail("По визиту есть удержанная предоплата. Такой визит нужно проверить вручную.")
        if (sale.get("kkm_state") or {}).get("transactions"):
            fail("По визиту есть операции фискализации. Нужна ручная проверка.")
        return sale

    async def prepare_execution(self, appt, plan, *, preview=False, _purchase_checks_only=False):
        from altegio import Prepared
        if plan.membership_advance and not _purchase_checks_only:
            from visit_checkout import prepare
            return await prepare(self,appt,plan,preview=preview)
        if plan.membership_topup and not _purchase_checks_only:
            from visit_checkout import prepare
            return await prepare(self, appt, plan, preview=preview)
        if plan.membership_purchase and not _purchase_checks_only:
            from visit_checkout import prepare
            return await prepare(self, appt, plan, preview=preview)
        if not _purchase_checks_only:
            self._visit_checkout=None
        self._closing = None
        kinds = [step.kind for step in plan.steps]
        if any(kind in ("set_promo", "create_certificate") for kind in kinds):
            fail("В отчёте акция или залог с сертификатом. Эти операции ещё не подключены; оплаты и списания не выполнены.")
        if not preview and not plan.execution_quote:
            fail("Этот план создан до проверки оплат. Пришлите отчёт заново для нового подтверждения.")
        raw = await self._raw_record(appt.id)
        current = self._appointment(raw)
        integer(current.client_id)
        integer(current.visit_id)
        guest = current.client_id == 0
        from booking_policy import skip_reason
        reason=skip_reason(self.location_id,guest=guest,self_booking=plan.client_self_booking,missing_date=plan.next_date_missing)
        if plan.skip_next_reason!=reason or (reason and 'create_next' in kinds):
            fail("Порядок закрытия не совпадает с наличием карточки клиента. Подготовьте отчёт заново.")
        if guest and (any(k in ('pay_membership', 'pay_deposit') for k in kinds) or plan.membership_purchase
                      or plan.reported_debt or plan.reported_prepayment):
            fail("Без карточки можно оплатить текущие услуги наличными или переводом. Для абонемента, депозита, долга или сертификата нужна однозначная карточка клиента.")
        if (current.location_id, current.client_id, current.dt, current.team_member_id) != (self.location_id, appt.client_id, appt.dt, appt.team_member_id) or current.attendance != 2 or current.deleted:
            fail("Запись или её статус изменились. Выберите её заново.")
        now = datetime.now(ZoneInfo(os.getenv("BUSINESS_TIMEZONE", "Asia/Qyzylorda"))).replace(tzinfo=None)
        if current.dt > now:
            fail("Время текущего визита ещё не наступило. Закрытие не выполнено.")
        if not current.payment_check_complete or current.has_payments or current.receipt_printed or raw.get("is_update_blocked") or raw.get("activity_id") or raw.get("event_id"):
            fail("У визита уже есть оплаты, списания, чек либо ограничения редактирования. Нужна ручная проверка.")
        documents = [d for d in raw.get("documents", []) if d.get("type_id") == 7 and d.get("company_id") == self.location_id
                     and d.get("visit_id") == current.visit_id and d.get("record_id") == current.id]
        if len(documents) != 1 or documents[0].get("is_sale_bill_printed"):
            fail("Не найден однозначный документ этого визита без напечатанного чека.")
        document_id = integer(documents[0]["id"], positive=True)
        _, sale = await asyncio.gather(self._single_visit(current.id), self._sale(document_id))
        state = sale["state"]
        if state["payment_transactions"] or state["loyalty_transactions"]:
            fail("В документе уже есть оплаты или списания. Повторное закрытие запрещено.")
        ids = sorted(integer(s["id"], positive=True) for s in raw["services"])
        items = state["items"]
        if not ids or len(set(ids)) != len(ids) or sorted(integer(i.get("service_id"), positive=True) for i in items) != ids or any(i.get("record_id") != current.id or integer(i.get("amount"), positive=True) != 1 for i in items):
            fail("Визит содержит товары, составные услуги или несколько единиц услуги. Нужна ручная проверка.")
        amount_due = due(sale)
        if sum(integer(item.get("cost_to_pay_total")) for item in items) != amount_due:
            fail("Итог позиций документа не совпадает с доступной суммой оплаты.")
        gift_service=approved_free_service(plan,current,items,amount_due)
        if amount_due <= 0 and gift_service is None:
            fail("У визита нет неоплаченного остатка. Списание не выполнено.")
        if plan.reported_services:
            actual = sorted((normalized(s["name"]), s["price"]) for s in current.services)
            reported = sorted((normalized(s["name"]), s["price"]) for s in plan.reported_services)
            # Masters name promos freely ("Акция: 2 зоны" for "Акция Бикини"): a promo of the same price is the same service.
            # The only promo of the record also matches a line named after its zones («Бикини подмышки», «1 посещение») at the same price.
            promo = lambda name: name.startswith("акция")
            sole = sum(promo(name) for name, _ in actual) == 1
            same = lambda a, b: a == b or (len(a) == len(b) and all(x[1] == y[1] and (x[0] == y[0] or (promo(x[0]) and (promo(y[0]) or sole)))
                                                                    for x, y in zip(sorted(a, key=lambda r: (r[1], r[0])), sorted(b, key=lambda r: (r[1], r[0])))))
            if not same(actual, reported):
                detail = lambda rows: '; '.join(f"{s['name']} — {s['price']:,}".replace(',', ' ') for s in rows)
                fail(f"В отчёте: {detail(plan.reported_services)}. В записи Altegio: {detail(current.services)}. Уточните услугу или сумму; оплата не выполнена.")
        service_debt = approved_service_remainder(plan, current, items, amount_due)
        payments = []
        summary = ["Запись без карточки: закрываем только текущий визит. Следующую запись не создаём."] if guest else []
        for step in plan.steps:
            if _purchase_checks_only:
                break
            if step.kind not in ("pay_account", "pay_deposit", "pay_membership"):
                continue
            options = [m for m in sale["payment_methods"] if m.get("is_applicable") is True]
            if step.kind == "pay_account":
                is_cash = step.args["method"] == "cash"
                options = [m for m in options if m.get("slug") == "account" and (m.get("account") or {}).get("is_cash") is is_cash]
                label = "наличные" if is_cash else "перевод"
                key = "account_id"
            elif step.kind == "pay_deposit":
                options = [m for m in options if m.get("slug") == "deposit"] if plan.selected_certificate_id is None else []
                label, key = "депозит", "deposit_id"
                if not options:
                    cards=[m for m in sale['payment_methods'] if m.get('is_applicable') is True and m.get('slug')=='loyalty_certificate']
                    if plan.selected_certificate_id is not None:
                        chosen = integer(plan.selected_certificate_id, positive=True)
                        cards = [m for m in cards if m.get('loyalty_certificate_id') == chosen]
                    options=[m for m in cards if integer(m.get('applicable_amount'))>=step.args['amount']]
                    label,key='сертификат предоплаты','loyalty_certificate_id'
                    if not options and not _purchase_checks_only:
                        # Owner 2026-12-09: a prepayment kept on several certificates (100 000 + 2 000) is spent
                        # from each of them whole, when exactly one set of the client's certificates gives the sum.
                        parts=certificate_split(cards,step.args['amount'])
                        if parts is None:
                            fail(f"Не найден единственный подходящий способ оплаты: {label}. Нужен выбор кассы/абонемента вручную.")
                        for option in parts:
                            payments.append(await self._certificate_payment(current,option,integer(option.get('applicable_amount'),positive=True)))
                        summary.append(f'Предоплата {step.args["amount"]} будет списана с {len(parts)} проверенных сертификатов клиента.')
                        continue
            else:
                options = [m for m in options if m.get("slug") == "loyalty_abonement" and m.get("applicable_count") == 1]
                if plan.selected_membership_id is not None:
                    options = [m for m in options if m.get("loyalty_abonement_id") == plan.selected_membership_id]
                label, key = "абонемент", "loyalty_abonement_id"
            if len(options) != 1:
                fail(f"Не найден единственный подходящий способ оплаты: {label}. Нужен выбор кассы/абонемента вручную.")
            option = options[0]
            payment = {"kind": step.kind, "method": {"slug": option["slug"], key: integer(option.get(key), positive=True)}}
            if step.kind=='pay_deposit' and option['slug']=='loyalty_certificate':
                payment=await self._certificate_payment(current,option,step.args['amount'])
                summary.append(f'Предоплата {step.args["amount"]} будет списана с проверенного сертификата клиента.')
            if step.kind == "pay_account":
                payment["cash"] = is_cash
            if step.kind == "pay_membership":
                member=option.get('loyalty_abonement',{})
                before, total = membership_balance(member,effective_total=getattr(self,'_membership_bonus_totals',{}).get(option['loyalty_abonement_id']))
                if before < 1 or len(ids) != 1 or integer(option.get("applicable_amount")) < amount_due:
                    fail("Абонемент не покрывает ровно один визит целиком.")
                expiration = option["loyalty_abonement"].get("expiration_date")
                if expiration and datetime.fromisoformat(expiration).replace(tzinfo=None) <= now:
                    fail("Срок абонемента истёк.")
                payment.update(before=before, total=total, amount=amount_due)
                nominal=integer(member.get('type',{}).get('united_balance_services_count'),positive=True)
                if total>nominal:payment.update(nominal_total=nominal,bonus_visits=total-nominal)
                payment['type_title'] = option['loyalty_abonement'].get('type', {}).get('title')
                number = str(option["loyalty_abonement"].get("number") or "")
                if option["loyalty_abonement"].get("type", {}).get("is_code_required") and not number:
                    fail("Для списания требуется номер абонемента.")
                if number:
                    payment["number"] = number
                summary.append(f"Абонемент: после списания {before - 1}/{total}.")
            else:
                amount = integer(step.args["amount"], positive=True)
                cap = integer(option.get("applicable_amount"))
                if cap < amount or (option.get("is_partial_allowed") is False and cap != amount):
                    fail(f"Недостаточно доступной суммы для оплаты: {label}.")
                payment["amount"] = amount
                title = (option.get("account") or {}).get("title", label)
                summary.append(f"{label.capitalize()}: {title}, сумма {amount:,}.".replace(",", " "))
            payments.append(payment)
        if not _purchase_checks_only and ((not payments and gift_service is None) or sum(p["amount"] for p in payments) + (service_debt["amount"] if service_debt else 0) != amount_due or (any(p["kind"] == "pay_membership" for p in payments) and len(payments) != 1)):
            fail("Оплаты отчёта не покрывают точный остаток документа Altegio.")
        from financial_context import financial_context
        memberships = [p["method"]["loyalty_abonement_id"] for p in payments if p["kind"] == "pay_membership"]
        finance = None if (_purchase_checks_only or guest) else await financial_context(self, raw, memberships[0] if memberships else None,
                                                                            plan.reported_debt, plan.reported_prepayment)
        if finance and finance.get('membership') is not None:
            from closing_policy import debt_suffix
            next_step=next((s for s in plan.steps if s.kind=='create_next'),None)
            if next_step:
                comment=re.sub(r'\s*долг\s+\d+', '', next_step.args['comment_template'])
                suffix=debt_suffix(finance['debt'])
                if 'ост {balance}' in comment:
                    comment=comment.replace('ост {balance}', 'ост {balance}'+suffix)
                elif suffix:
                    comment=(suffix.strip()+' '+comment).strip()
                if preview:
                    next_step.args['comment_template']=comment
                    next_step.text=next_step.text.split('; комментарий:')[0]+'; комментарий: '+comment
                elif next_step.args['comment_template']!=comment:
                    fail('Комментарий отличается от точного долга выбранного абонемента.')
        if finance and (memberships or plan.reported_debt is not None):
            summary.append(f"Долг по выбранному абонементу проверен: {finance['debt']}.")
        if finance and finance["prepayment"] is not None:
            summary.append(f"Остаток сертификатов проверен: {finance['prepayment']}.")
        if reason:
            missing_phone = guest and not guest_client(raw).get('phone')
            if not guest:summary.append('Дата следующего визита не указана; следующая запись не создаётся.' if reason=='no_next_date' else 'Клиент запишется сам; следующая запись не создаётся.' if reason=='client_self_booking' else 'По правилу филиала следующая запись не создаётся.')
            if missing_phone:
                summary.append('Номер телефона не указан. После закрытия бот отдельно сообщит об этом.')
            quote = {"version": 2, "location": self.location_id, "appointment": current.id, "document": document_id,
                     "source": source_fingerprint(raw), "state": state_fingerprint(sale), "due": amount_due,
                     "payments": [{k: v for k, v in p.items() if k != "number"} for p in payments],
                     "financial_context": finance, "next": None,
                     "skip_next_reason": reason, "missing_phone": missing_phone}
            if gift_service:
                quote['gift_service'] = gift_service
            if service_debt:
                quote['service_debt'] = service_debt
            if not preview and quote != plan.execution_quote:
                fail("После подготовки изменились визит, данные клиента или касса. Подготовьте отчёт заново; оплата не выполнена.")
            prepared = Prepared(current.team_member_id, None, None, quote=quote, summary=summary)
            self._closing = {"appointment": current, "source": quote["source"], "sale": sale, "guest": guest,
                             "document": document_id, "payments": payments, "next_index": 0, "prepared": prepared,
                             "approved_service_debt": service_debt}
            return prepared
        next_args = plan.steps[-1].args
        auto_time = bool(next_args.get("auto_time") and preview)
        if (not auto_time and next_args["dt"] <= now) or next_args["dt"].date() < now.date() or next_args["dt"].second or next_args["dt"].minute % 5:
            fail("Следующий визит должен быть в будущем, время — с шагом 5 минут.")
        next_ids = plan.selected_next_service_ids
        if next_ids is not None:
            if (not isinstance(next_ids, list) or not 1 <= len(next_ids) <= 10
                    or any(type(v) is not int or v <= 0 for v in next_ids)
                    or len(set(next_ids)) != len(next_ids) or next_args['service']):
                fail('Не подтверждён однозначный выбор услуг следующего визита.')
        self._next_services = await self._booking_services(next_ids if next_ids is not None else ids, next_args["service"])
        self._technical_break = integer(raw.get("technical_break_duration") or 0)
        if self._technical_break > 3600 or self._technical_break % 300:
            fail("Не удалось проверить технический перерыв следующей записи.")
        self._next_records = await self.list_appointments(next_args["dt"].date())
        if auto_time:
            prepared = await self._first_available(current, next_args["service"], next_args["dt"].date(), now)
        else:
            prepared = await self.choose_next_master(current, next_args["service"], next_args["dt"])
        if any(a.client_id == current.client_id and a.dt == prepared.dt and a.attendance != -1 for a in self._next_records):
            fail("У клиента уже есть запись на время следующего визита. Новую не создаю.")
        duration = self._booking_duration(prepared.team_member_id)
        staff = await self.team_members()
        summary.append(f"Следующая запись: {prepared.dt:%d.%m.%Y %H:%M}. Мастер: {staff[prepared.team_member_id]}. Длительность: {duration // 60} мин. Статус: «ожидает».")
        # Не сохраняем номер абонемента, комментарий текущей записи и сырой ответ API.
        quote = {"version": 2, "location": self.location_id, "appointment": current.id, "document": document_id,
                 "source": source_fingerprint(raw), "state": state_fingerprint(sale), "due": amount_due,
                 "payments": [{k: v for k, v in p.items() if k != "number"} for p in payments],
                 "financial_context": finance,
                 "next": {"staff": prepared.team_member_id, "waiting": prepared.uses_waiting_list, "overbook": prepared.overbook,
                          "services": [{"id": s["id"], "price": s["price"]} for s in self._next_services], "duration": duration,
                          "technical_break": self._technical_break, "dt": prepared.dt.isoformat()}}
        if gift_service:
            quote['gift_service'] = gift_service
        if service_debt:
            quote['service_debt'] = service_debt
        if not preview and quote != plan.execution_quote:
            fail("После подготовки изменились визит, баланс, касса или следующее окно. Пришлите отчёт заново; деньги не списаны.")
        prepared.quote, prepared.summary = quote, summary
        self._closing = {"appointment": current, "source": quote["source"], "sale": sale,
                         "guest": guest,
                         "document": document_id, "payments": payments, "next_index": 0,
                         "prepared": prepared, "duration": duration, "approved_service_debt": service_debt}
        return prepared

    async def _booking_services(self, current_ids, title):
        if title and re.search(r'акци',title,re.I):
            mapped = promo_next_title(title)
            if not mapped:
                fail('На следующий сеанс нужна обычная услуга: акционные услуги запрещены.')
            title = mapped
        ids = current_ids
        if title:
            matches, spaced, loose = [], [], []
            # Branches name the same service «ЛЭ Комплекс 2» or «Комплекс 2»: the exact title wins, the prefix is a fallback.
            bare = lambda value: re.sub(r"\s+", "", re.sub(r"^лэ\s*", "", normalized(value)))
            squeeze = lambda value: re.sub(r"\s+", "", normalized(value))  # «Комплекс3» = «Комплекс 3»
            for page in range(1, 101):
                rows = (await self._request("GET", f"/locations/{self.location_id}/services", api_version=2, params={"page": page, "limit": 100}))["data"]
                if not isinstance(rows, list):
                    fail("Не удалось проверить каталог услуг.")
                matches.extend(integer(row["id"], positive=True) for row in rows if normalized(row["attributes"]["title"]) == normalized(title))
                spaced.extend(integer(row["id"], positive=True) for row in rows if squeeze(row["attributes"]["title"]) == squeeze(title))
                loose.extend(integer(row["id"], positive=True) for row in rows if bare(row["attributes"]["title"]) == bare(title))
                if len(rows) < 100:
                    break
            else:
                fail("Каталог услуг загружен не полностью.")
            if not matches:
                matches = spaced or loose
            if len(matches) != 1:
                fail("Не найдена единственная услуга следующей записи по точному названию.")
            ids = matches
        result = []
        for service_id in ids:
            meta, legacy = await asyncio.gather(
                self._request("GET", f"/locations/{self.location_id}/services/{service_id}", api_version=2, params=[("include[]", "resources"), ("include[]", "company_links")]),
                self._request("GET", f"/services/{self.location_id}/{service_id}"))
            # A resource linked to the service is not booked by the salon (owner: «там нету никакого ресурса»), so the record carries the service alone.
            if any(x.get("attributes", {}).get("composite_service_id") for x in meta.get("included", [])):
                fail("Следующая услуга составная. Автоматическое создание пока недоступно.")
            service = legacy["data"]
            names=[service.get('title',''),meta['data'].get('attributes',{}).get('title','')]
            if any(re.search(r'акци',name,re.I) for name in names):
                mapped = None if title else next((promo_next_title(name) for name in names if promo_next_title(name)), None)
                if mapped:
                    return await self._booking_services(current_ids, mapped)
                fail('На следующий сеанс нужна обычная услуга вместо акции. Укажите зону или комплекс.')
            if integer(service.get("id"), positive=True) != service_id or service.get("active") != 1 or service.get("is_multi"):
                fail("Услуга следующей записи недоступна для обычного визита.")
            price = integer(service.get("price_min"))
            if integer(service.get("price_max")) != price:
                fail("У следующей услуги указан диапазон цен. Нужно уточнить точную цену до оплаты визита.")
            result.append({"id": service_id, "price": price, "staff": {integer(s["id"], positive=True): integer(s["seance_length"], positive=True) for s in service["staff"]}})
        return result

    def _booking_duration(self, staff_id):
        durations = [s["staff"].get(staff_id) for s in self._next_services]
        if not durations or any(not d or d % 300 for d in durations):
            fail("Мастер не привязан ко всем услугам либо длительность не проверена.")
        return sum(durations) + self._technical_break

    async def is_master_free(self, team_member_id, service, dt):
        if any(team_member_id not in s["staff"] for s in self._next_services):
            return False
        slots = await self._calendar_slots(team_member_id, dt.date())
        return self._fits_slots(slots, team_member_id, dt)

    def _fits_slots(self, slots, team_member_id, dt):
        duration = self._booking_duration(team_member_id)
        if (dt + timedelta(seconds=duration)).date() != dt.date():
            return False
        return all(slots.get((dt + timedelta(seconds=offset)).strftime("%H:%M")) is True for offset in range(0, duration, 300))

    async def _calendar_slots(self, team_member_id, day):
        rows = (await self._request("GET", f"/timetable/seances/{self.location_id}/{team_member_id}/{day:%Y-%m-%d}"))["data"]
        if not isinstance(rows, list) or any(type(row.get("is_free")) is not bool for row in rows):
            fail("Не удалось проверить всё свободное окно следующего визита.")
        try:
            slots = {datetime.strptime(row["time"], "%H:%M").strftime("%H:%M"): row["is_free"] for row in rows}
        except (KeyError, TypeError, ValueError):
            fail("Altegio вернул некорректное время свободных окон.")
        if len(slots) != len(rows):
            fail("Расписание вернуло повторяющиеся интервалы.")
        return slots

    async def _first_available(self, appt, service, day, now):
        """Первое полное окно с 09:00; при равном времени — прежний мастер."""
        from altegio import Prepared
        masters = await self.working_masters(day)
        qualified = [key for key in masters if all(key in s["staff"] for s in self._next_services)]
        # Одно чтение календаря на мастера, а не запрос для каждой пятиминутки.
        calendars = await asyncio.gather(*(self._calendar_slots(key, day) for key in qualified))
        start = datetime.combine(day, datetime.strptime("09:00", "%H:%M").time())
        cutoff = max(now, appt.dt)
        candidates = []
        for master, slots in zip(qualified, calendars):
            for time, free in slots.items():
                dt = datetime.combine(day, datetime.strptime(time, "%H:%M").time())
                if free and dt >= start and dt > cutoff and self._fits_slots(slots, master, dt):
                    candidates.append((dt, master != appt.team_member_id, master))
        if candidates:
            dt, _, master = min(candidates)
            return Prepared(master, service, dt)
        # По прежнему правилу: нет подходящих окон — «Лист ожидания».
        dt = start
        if dt <= cutoff:
            dt = cutoff.replace(second=0, microsecond=0) + timedelta(minutes=1)
            dt += timedelta(minutes=(-dt.minute) % 5)
        if dt.date() != day:
            fail("На указанную дату не осталось будущего времени. Уточните дату следующего визита.")
        if masters:
            # Owner 11.12: never «Лист ожидания» while a master is on the schedule; book that master over the busy slot.
            if not qualified:
                fail("Мастер по расписанию не привязан к услуге следующей записи. Запись не создаю.")
            master = appt.team_member_id if appt.team_member_id in qualified else qualified[0]
            return Prepared(master, service, dt, overbook=True)
        waiting = [key for key, name in (await self.team_members()).items() if self.is_waiting_list(name)]
        if len(waiting) != 1:
            fail("В филиале не найден однозначный сотрудник «Лист ожидания».")
        return Prepared(waiting[0], service, dt, uses_waiting_list=True)

    async def _unchanged(self, *, allowed_attendance=(1, 2)):
        context = self._closing
        if not context:
            fail("Не выполнена подготовка визита.")
        raw, sale, _ = await asyncio.gather(self._raw_record(context["appointment"].id), self._sale(context["document"]), self._single_visit(context["appointment"].id))
        if raw.get("attendance") not in allowed_attendance or raw.get("deleted") or raw.get("is_sale_bill_printed") or source_fingerprint(raw, guest=context.get("guest", False)) != context["source"] or state_fingerprint(sale) != state_fingerprint(context["sale"]):
            fail("Визит изменился во время выполнения. Остановился; проверьте Altegio вручную.")
        return sale

    async def _pay(self, appt, kind, amount=None, method=None):
        context = self._context_for(appt)
        if context["next_index"] >= len(context["payments"]):
            fail("Нет подготовленной операции оплаты.")
        payment = context["payments"][context["next_index"]]
        expected_kind = "cash" if payment.get("cash") else "transfer"
        if payment["kind"] != kind or (amount is not None and amount != payment["amount"]) or (method is not None and method != expected_kind):
            fail("Операция не совпадает с подготовленным планом.")
        if kind=='pay_deposit' and payment['method']['slug']=='loyalty_certificate':
            from visit_checkout import payment as post_payment,check_card
            from membership_purchase import certificate_valid
            card=await check_card(self,appt,payment['method']['loyalty_certificate_id'],payment['certificate_before'])
            if not certificate_valid(card) or str(card.get('number') or '')!=payment['number']:
                fail('Сертификат предоплаты изменился перед списанием.')
            sale=await self._unchanged();ctx={'base':context,'sale':sale}
            targets={i['id'] for i in sale['state']['items'] if i.get('service_id')}
            await post_payment(self,ctx,context['document'],{'method':payment['method'],'amount':payment['amount'],'number':payment['number']},targets)
            await check_card(self,appt,payment['method']['loyalty_certificate_id'],payment['certificate_before']-payment['amount'])
            context['sale']=ctx['sale'];context['next_index']+=1
            return None
        before = await self._unchanged()
        options = [m for m in before["payment_methods"] if m.get("is_applicable") is True
                   and all(m.get(key) == value for key, value in payment["method"].items())]
        if len(options) != 1 or integer(options[0].get("applicable_amount")) < payment["amount"]:
            fail("Перед оплатой изменился доступный способ оплаты или его баланс.")
        option = options[0]
        if kind == "pay_account" and (option.get("account") or {}).get("is_cash") is not payment["cash"]:
            fail("Тип выбранной кассы изменился. Оплата остановлена.")
        if kind == "pay_membership" and (option.get("applicable_count") != 1 or membership_balance(option.get("loyalty_abonement", {})) != (payment["before"], payment["total"]) or str(option["loyalty_abonement"].get("number") or "") != str(payment.get("number") or "")):
            fail("Абонемент изменился непосредственно перед списанием. Списание остановлено.")
        if payment["amount"] > due(before):
            fail("Сумма больше текущего остатка визита.")
        body = {"method": payment["method"]}
        if kind != "pay_membership":
            body["amount"] = payment["amount"]
        elif payment.get("number"):
            body["number"] = payment["number"]
        await self._request("POST", f"/locations/{self.location_id}/sale/{context['document']}/payment", json={"payment": body})
        after = await self._sale(context["document"])
        key = "payment_transactions" if kind == "pay_account" else "loyalty_transactions"
        other = "loyalty_transactions" if key == "payment_transactions" else "payment_transactions"
        old = {integer(row["id"], positive=True): row for row in before["state"][key]}
        new = {integer(row["id"], positive=True): row for row in after["state"][key]}
        additions = [row for identity, row in new.items() if identity not in old]
        if any(new.get(identity) != row for identity, row in old.items()) or not additions or before["state"][other] != after["state"][other]:
            fail("Не удалось проверить отдельную операцию оплаты. Повтор запрещён.")
        if kind == "pay_membership":
            balance = verify_membership_redemption(payment, after, additions, context["document"])
        else:
            identity_key = "account_id" if kind == "pay_account" else "deposit_id"
            def identity(row):
                return row.get("account_id") if kind == "pay_account" else (row.get("deposit") or {}).get("id")
            if any(identity(row) != payment["method"][identity_key] for row in additions) or sum(integer(row.get("amount"), positive=True) for row in additions) != payment["amount"] or due(after) != due(before) - payment["amount"]:
                fail("Сумма или источник оплаты не подтверждены чтением Altegio.")
            balance = None
        context["sale"] = after
        context["next_index"] += 1
        self.last_result = {"document": context["document"], "transaction_ids": [row["id"] for row in additions]}
        return balance

    async def pay_with_account(self, appt, method, amount):
        await self._pay(appt, "pay_account", amount, method)

    async def pay_with_deposit(self, appt, amount):
        # One report deposit may be spread over several certificates, each a separate verified payment.
        context = self._context_for(appt)
        paid = 0
        while paid < amount:
            if context["next_index"] >= len(context["payments"]) or context["payments"][context["next_index"]]["kind"] != "pay_deposit":
                fail("Нет подготовленной операции оплаты.")
            part = context["payments"][context["next_index"]]["amount"]
            await self._pay(appt, "pay_deposit", part)
            paid += part
        if paid != amount:
            fail("Сумма предоплаты не совпала с подготовленным планом.")

    async def _certificate_payment(self, current, option, amount):
        from loyalty_data import client_loyalty
        from membership_purchase import certificate_valid
        payment = {"kind": "pay_deposit", "method": {"slug": "loyalty_certificate", "loyalty_certificate_id": integer(option.get("loyalty_certificate_id"), positive=True)}}
        cards = [c for c in (await client_loyalty(self, current.client_id))['certificates'] if c['id'] == payment['method']['loyalty_certificate_id']]
        if len(cards) != 1 or not certificate_valid(cards[0]) or integer(cards[0]['balance']) < amount:
            fail('Не подтверждён активный сертификат предоплаты этого клиента.')
        payment['certificate_before'] = integer(cards[0]['balance'])
        payment['number'] = str(cards[0].get('number') or '')
        if not payment['number']:
            fail('Не получен код сертификата предоплаты.')
        payment['amount'] = amount
        return payment

    async def pay_with_membership(self, appt):
        return await self._pay(appt, "pay_membership")

    async def mark_attended(self, appt):
        self._context_for(appt)
        sale = await self._unchanged()
        approved=self._closing.get('approved_goods_debt') or self._closing.get('approved_service_debt')
        expected=approved['amount'] if approved else 0
        if approved:
            from financial_context import item_debt
            if item_debt(sale,approved['item'])[0]!=expected:
                fail('Долг покупки в карточке визита изменился перед закрытием.')
        if due(sale) != expected or self._closing["next_index"] != len(self._closing["payments"]):
            fail("Оплаты ещё не завершены. Статус не изменён.")
        raw = await self._raw_record(appt.id)
        if raw.get("attendance") not in (1, 2) or source_fingerprint(raw, guest=self._closing.get("guest", False)) != self._closing["source"]:
            fail("Запись изменилась непосредственно перед сменой статуса.")
        if raw["attendance"] != 1:
            await self._request("POST", f"/locations/{self.location_id}/appointments/{appt.id}/attendance", json={"attendance": 1})
        verified = await self._raw_record(appt.id)
        if verified.get("attendance") != 1 or source_fingerprint(verified, guest=self._closing.get("guest", False)) != self._closing["source"]:
            fail("Статус «пришла» или сохранность текущего комментария не подтверждены.")
        await self._unchanged()

    async def create_appointment(self, appt, team_member_id, service, dt, comment, status="waiting"):
        from booking_policy import NO_NEXT_LOCATIONS
        if self.location_id in NO_NEXT_LOCATIONS:
            fail('По правилу этого филиала следующая запись не создаётся.')
        context = self._context_for(appt)
        if context.get('guest'):
            fail('Для записи без карточки следующая запись не создаётся.')
        prepared = context["prepared"]
        if context.get('approved_service_debt'):
            from financial_context import item_debt
            debt = context['approved_service_debt']
            latest_sale = await self._unchanged()
            if due(latest_sale) != debt['amount'] or item_debt(latest_sale, debt['item'])[0] != debt['amount']:
                fail('Перед следующей записью изменился разрешённый долг услуги.')
        if (team_member_id, service, dt, status) != (prepared.team_member_id, prepared.service, prepared.dt, "waiting"):
            fail("Следующая запись не совпадает с подготовленным планом.")
        finance = (prepared.quote or {}).get("financial_context")
        if finance and (finance.get("membership") is not None or finance.get("prepayment") is not None):
            from financial_context import financial_context
            latest = await financial_context(self, await self._raw_record(appt.id), finance.get("membership"),
                                              finance.get("reported_debt"), finance.get("prepayment"),
                                              certificate_ids=finance.get('certificate_ids'),prepayment_is_snapshot=True)
            fields = ("membership", "debt", "prepayment", "purchase_document", "purchase_item", "certificates")
            if any(latest.get(field) != finance.get(field) for field in fields):
                fail("Перед следующей записью изменились долг или сертификат. Проверьте выполненные шаги; повторное списание запрещено.")
        if not prepared.uses_waiting_list and not prepared.overbook and not await self.is_master_free(team_member_id, service, dt):
            fail("Окно следующего визита уже занято. Проверьте выполненные оплаты; повторное списание запрещено.")
        existing = await self.list_appointments(dt.date())
        if any(a.client_id == appt.client_id and a.dt == dt and a.attendance != -1 for a in existing):
            fail("Следующая запись уже появилась. Вторую не создаю.")
        client = {"id": appt.client_id}
        body = {"staff_id": team_member_id, "services": [{"id": s["id"], "cost": s["price"], "first_cost": s["price"], "discount": 0} for s in self._next_services],
                "client": client, "datetime": dt.isoformat(), "seance_length": context["duration"],
                "technical_break_duration": self._technical_break,
                "comment": comment, "attendance": 0, "save_if_busy": prepared.uses_waiting_list or prepared.overbook,
                "send_sms": False, "sms_remain_hours": 0, "email_remain_hours": 0,
                "api_id": f"lalaser-next-{self.location_id}-{appt.id}"}
        result = (await self._request("POST", f"/locations/{self.location_id}/appointments", json=body))["data"]
        # Сервер возвращает одну запись объектом; некоторые версии — массивом из одного объекта.
        if isinstance(result, dict) and "id" in result:
            result = [result]
        if not isinstance(result, list) or len(result) != 1:
            fail("Altegio не подтвердил создание единственной следующей записи.")
        identity = integer(result[0].get("id"), positive=True)
        raw = await self._raw_record(identity)
        verified = self._appointment(raw)
        client_matches = verified.client_id == client['id']
        if not client_matches or (verified.team_member_id, verified.dt, verified.attendance) != (team_member_id, dt, 0) or raw.get("comment") != comment or raw.get("seance_length") != context["duration"] or sorted((s["id"], s["price"]) for s in verified.services) != sorted((s["id"], s["price"]) for s in self._next_services):
            fail("Параметры следующей записи не подтверждены. Проверьте её вручную.")
        self.last_result = {"next_appointment_id": identity}
