"""Ручное восстановление после продажи либо после единственного платежа сертификатом.

Не вызывается ботом автоматически. Транспорт запрещает повторную продажу и любые
действия, кроме ещё не начатых шагов лично подтверждённого плана.
"""
import copy
import json

from executor import execute_prepared_steps
from loyalty_data import client_loyalty
from membership_purchase import purchase_offer, loyalty_stamp, verify_created_membership, validate_purchase_sale, verify_sale_date
from recovery import _confirmed_plan
from visit_closing import VisitClosing, fail, integer


async def recover_sold_membership(store, alt, key, owner, chat, *, apply=False):
    plan = _confirmed_plan(store, key, owner, chat)
    quote = plan.execution_quote
    if not quote or quote.get("version") != 3 or not plan.membership_purchase or plan.location_id != alt.location_id:
        fail("Нет подтверждённого плана продажи нового абонемента.")
    expected_events = [(1, "create_membership_document", "started"), (1, "create_membership_document", "done"),
                       (2, "sell_membership", "started")]
    existing_events = store.db.execute("SELECT step,kind,state FROM events WHERE location=? AND appointment=? ORDER BY rowid", (alt.location_id, plan.appointment_id)).fetchall()
    stage = 2
    if existing_events == expected_events + [(2, "sell_membership", "done"), (3, "pay_purchase_certificate", "started")]:
        stage = 3
        expected_events = existing_events
    def journal():
        row = store.db.execute("SELECT state FROM executions WHERE location=? AND appointment=?", (alt.location_id, plan.appointment_id)).fetchone()
        events = store.db.execute("SELECT step,kind,state FROM events WHERE location=? AND appointment=? ORDER BY rowid", (alt.location_id, plan.appointment_id)).fetchall()
        if not row or row[0] != "needs_review" or events != expected_events:
            fail("Есть другие начатые шаги или восстановление уже выполнялось. Повтор запрещён.")
    journal()
    results = {number: json.loads(body) for number, body in store.db.execute(
        "SELECT step,body FROM execution_results WHERE location=? AND appointment=?", (alt.location_id, plan.appointment_id))}
    if set(results) != set(range(1, stage + 1)) or results[1].get("document") != results[2].get("document"):
        fail("В журнале нет однозначных ID созданной продажи.")
    document_id = integer(results[1].get("document"), positive=True)
    item_id = integer(results[2].get("item"), positive=True)
    if stage == 3 and (results[3].get("document") != document_id or not isinstance(results[3].get("transaction_ids"), list) or not results[3]["transaction_ids"]):
        fail("Нет ID проводок сертификата для сверки. Повторная оплата запрещена.")
    original_request = alt._request
    permit = {"payments": [], "index": 0, "membership": None, "redeemed": False, "attended": False, "booked": False}

    async def guarded(method, path, **kwargs):
        if method == "GET":
            return await original_request(method, path, **kwargs)
        if not apply or method != "POST":
            fail("Сверка не разрешает изменения.")
        body = kwargs.get("json", {})
        if path == f"/locations/{alt.location_id}/sale/{document_id}/payment":
            index = permit["index"]
            if index >= len(permit["payments"]) or body != {"payment": permit["payments"][index]}:
                fail("Платёж не относится к оставшимся шагам подтверждённого плана.")
            permit["index"] += 1
        elif path == f"/locations/{alt.location_id}/sale/{quote['document']}/payment":
            if permit["index"] != len(permit["payments"]) or permit["redeemed"] or body != {"payment": permit["membership"]}:
                fail("Повторное или другое списание сеанса запрещено.")
            permit["redeemed"] = True
        elif path == f"/locations/{alt.location_id}/appointments/{plan.appointment_id}/attendance":
            if not permit["redeemed"] or permit["attended"] or body != {"attendance": 1}:
                fail("Изменение статуса не соответствует плану.")
            permit["attended"] = True
        elif path == f"/locations/{alt.location_id}/appointments":
            next_visit = quote["next"]
            comment = plan.steps[-1].args["comment_template"].replace("{balance}", f"{quote['purchase']['total'] - 1}/{quote['purchase']['total']}").strip()
            expected = {"staff_id": next_visit["staff"], "client": {"id": plan.client_id},
                        "services": [{"id": row["id"], "cost": row["price"], "first_cost": row["price"], "discount": 0} for row in next_visit["services"]],
                        "datetime": next_visit["dt"], "seance_length": next_visit["duration"], "technical_break_duration": next_visit["technical_break"],
                        "comment": comment, "attendance": 0, "save_if_busy": next_visit["waiting"], "send_sms": False,
                        "sms_remain_hours": 0, "email_remain_hours": 0, "api_id": f"lalaser-next-{alt.location_id}-{plan.appointment_id}"}
            if not permit["redeemed"] or permit["booked"] or body != expected:
                fail("Другая или повторная следующая запись запрещена.")
            permit["booked"] = True
        else:
            fail("Восстановление запрещает создание документов, продажу и другие изменения.")
        return await original_request(method, path, **kwargs)

    alt._request = guarded
    try:
        appt = await alt.get_appointment(plan.appointment_id)
        if appt.client_id != plan.client_id or appt.dt.date() != plan.visit_date or appt.dt.strftime("%H:%M") != plan.time:
            fail("Исходная запись клиента изменилась.")
        appt = await alt.validate_actionable(appt)
        checking = copy.deepcopy(plan)
        checking.steps[-1].args.pop("auto_time", None)
        prepared = await VisitClosing.prepare_execution(alt, appt, checking, preview=True, _purchase_checks_only=True)
        if any(prepared.quote.get(field) != quote.get(field) for field in ("location", "appointment", "document", "source", "state", "due", "next")):
            fail("Визит или следующая запись уже отличаются от подтверждённого плана.")
        base = copy.deepcopy(alt._closing)
        doc = (await alt._request("GET", f"/storage_operations/documents/{alt.location_id}/{document_id}"))["data"]
        if any(doc.get(k) != v for k, v in {"id": document_id, "type_id": 1, "company_id": alt.location_id, "storage_id": quote["purchase"]["storage"]}.items()):
            fail("Созданный документ не соответствует подтверждённой продаже.")
        verify_sale_date(doc, appt)
        loyalty = await client_loyalty(alt, appt.client_id)
        members = [row for row in loyalty["abonements"] if row.get("goods_transaction_id") == item_id and (row.get("type") or {}).get("id") == quote["purchase"]["type"]]
        if len(members) != 1:
            fail("Не найден единственный уже созданный абонемент.")
        member = members[0]
        before = dict(loyalty, abonements=[row for row in loyalty["abonements"] if row["id"] != member["id"]])
        if stage == 3:
            source = quote["purchase"].get("certificate")
            if not source:
                fail("В подтверждённом плане нет платежа сертификатом.")
            cards = [c for c in loyalty["certificates"] if c["id"] == source["id"]]
            if not cards and source["amount"] == source["before"]:
                redeemed = await client_loyalty(alt, appt.client_id, certificate_statuses=["redeemed"])
                cards = [c for c in redeemed["certificates"] if c["id"] == source["id"] and (c.get("status") or {}).get("slug") == "redeemed"]
            if len(cards) != 1 or integer(cards[0].get("balance")) != source["before"] - source["amount"]:
                fail("Не подтверждён остаток уже использованного сертификата.")
            restored = copy.deepcopy(cards[0])
            restored["balance"] = source["before"]
            if (restored.get("status") or {}).get("slug") == "redeemed":
                restored.update(status_id=2, status={"id": 2, "slug": "active", "title": "Activated"})
            # Это только реконструкция памяти для сравнения с исходным хешем,
            # не изменение сертификата. Совпадение всех прежних полей обязательно.
            before["certificates"] = [c for c in loyalty["certificates"] if c["id"] != source["id"]] + [restored]
        if loyalty_stamp(before) != quote["purchase"]["loyalty"]:
            fail("Сертификаты или другие абонементы изменились. Продолжение запрещено.")
        offer, card = await purchase_offer(alt, appt, plan.membership_purchase, before)
        if offer != quote["purchase"]:
            fail("Цена, кассы, долг или условия покупки изменились.")
        prepared.quote = quote
        ctx = {"plan": checking, "appt": appt, "offer": offer, "card_number": str((card or {}).get("number") or ""),
               "base": base, "prepared": prepared, "initial_loyalty": before, "document": document_id, "item": item_id,
               "member": None, "sale": None, "paid_certificate": stage == 3, "paid_accounts": 0, "code": str(member.get("number") or "")}
        alt._purchase = ctx
        await verify_created_membership(alt, appt, ctx, certificate_transactions=results[3]["transaction_ids"] if stage == 3 else None)
        if not apply:
            return {"document": document_id, "item": item_id, "membership": ctx["member"], "price": offer["price"],
                    "certificate": (offer["certificate"] or {}).get("amount", 0), "debt": offer["debt"], "next": quote["next"]["dt"]}
        if offer["certificate"] and stage == 2:
            permit["payments"].append({"method": {"slug": "loyalty_certificate", "loyalty_certificate_id": offer["certificate"]["id"]},
                                       "amount": offer["certificate"]["amount"], "number": ctx["card_number"]})
        permit["payments"].extend({"method": payment["method"], "amount": payment["amount"]} for payment in offer["payments"])
        permit["membership"] = {"method": {"slug": "loyalty_abonement", "loyalty_abonement_id": ctx["member"]}, "number": ctx["code"]}
        with store.db:
            journal()
            changed = store.db.execute("UPDATE executions SET state='recovering' WHERE location=? AND appointment=? AND state='needs_review'", (alt.location_id, appt.id)).rowcount
            if changed != 1:
                fail("Журнал уже захвачен другим процессом.")
            store.db.execute("INSERT INTO events VALUES (?,?,?,?,?)", (alt.location_id, appt.id, stage, "sell_membership" if stage == 2 else "pay_purchase_certificate", "done"))
            result = alt.last_result if stage == 2 else dict(results[3], reconciled=True)
            store.db.execute("UPDATE execution_results SET body=? WHERE location=? AND appointment=? AND step=?", (json.dumps(result), alt.location_id, appt.id, stage))
        completed = ["✅ Документ продажи проверен: повторно не создавался.", "✅ Уже созданный абонемент проверен: повторно не продавался."]
        if stage == 3:
            completed.append("✅ Оплата сертификатом проверена: повторно не списывался.")
        return await execute_prepared_steps(checking, alt, store, appt, prepared, start_number=stage + 1, completed=completed)
    finally:
        alt._request = original_request


async def recover_purchased_booking(store, alt, key, owner, chat, *, apply=False):
    """Оплата покупки и сеанс уже проведены: только сверка и подтверждённая запись."""
    from datetime import datetime
    from altegio import Prepared
    from financial_context import financial_context
    from visit_closing import source_fingerprint, state_fingerprint, verify_membership_redemption
    plan = _confirmed_plan(store, key, owner, chat)
    quote = plan.execution_quote
    if not plan.membership_purchase or not quote or quote.get("version") != 3 or plan.location_id != alt.location_id:
        fail("Нет подтверждённой покупки абонемента.")
    kinds = [step.kind for step in plan.steps]
    if kinds.count("pay_membership") != 1 or kinds[-2:] != ["mark_attended", "create_next"]:
        fail("Неподдерживаемая последовательность восстановления.")
    number = kinds.index("pay_membership") + 1
    expected_events = []
    for step_number, step in enumerate(plan.steps[:number], 1):
        expected_events.append((step_number, step.kind, "started"))
        if step_number < number:
            expected_events.append((step_number, step.kind, "done"))
    def journal():
        row = store.db.execute("SELECT state FROM executions WHERE location=? AND appointment=?", (alt.location_id, plan.appointment_id)).fetchone()
        events = store.db.execute("SELECT step,kind,state FROM events WHERE location=? AND appointment=? ORDER BY rowid", (alt.location_id, plan.appointment_id)).fetchall()
        if not row or row[0] != "needs_review" or events != expected_events:
            fail("Другие шаги уже начинались или журнал изменился. Повтор запрещён.")
    journal()
    results = {n: json.loads(body) for n, body in store.db.execute("SELECT step,body FROM execution_results WHERE location=? AND appointment=?", (alt.location_id, plan.appointment_id))}
    offer = quote["purchase"]
    document_id = integer(results.get(1, {}).get("document"), positive=True)
    item_id = integer(results.get(2, {}).get("item"), positive=True)
    member_id = integer(results.get(2, {}).get("membership"), positive=True)
    if results[2].get("document") != document_id:
        fail("ID продажи в журнале не совпадают.")
    original = alt._request
    wrote = False
    async def guarded(method, path, **kwargs):
        nonlocal wrote
        if method == "GET":
            return await original(method, path, **kwargs)
        target = quote["next"]
        body = kwargs.get("json", {})
        comment = plan.steps[-1].args["comment_template"].replace("{balance}", f"{offer['total'] - 1}/{offer['total']}").strip()
        expected = {"staff_id": target["staff"], "client": {"id": plan.client_id},
                    "services": [{"id": s["id"], "cost": s["price"], "first_cost": s["price"], "discount": 0} for s in target["services"]],
                    "datetime": target["dt"], "seance_length": target["duration"], "technical_break_duration": target["technical_break"],
                    "comment": comment, "attendance": 0, "save_if_busy": target["waiting"], "send_sms": False,
                    "sms_remain_hours": 0, "email_remain_hours": 0, "api_id": f"lalaser-next-{alt.location_id}-{plan.appointment_id}"}
        if not apply or wrote or method != "POST" or path != f"/locations/{alt.location_id}/appointments" or body != expected:
            fail("После сверки сеанса разрешена только одна подтверждённая следующая запись, без оплат и списаний.")
        wrote = True
        return await original(method, path, **kwargs)
    alt._request = guarded
    try:
        raw = await alt._raw_record(plan.appointment_id)
        appt = alt._appointment(raw)
        if appt.client_id != plan.client_id or appt.attendance != 1 or source_fingerprint(raw) != quote["source"]:
            fail("Текущий визит не соответствует подтверждённому и уже закрытому визиту.")
        await alt._single_visit(appt.id)
        doc = (await alt._request("GET", f"/storage_operations/documents/{alt.location_id}/{document_id}"))["data"]
        if any(doc.get(k) != v for k, v in {"id": document_id, "type_id": 1, "company_id": alt.location_id, "storage_id": offer["storage"]}.items()):
            fail("Не подтверждён документ продажи.")
        verify_sale_date(doc, appt)
        purchase = await validate_purchase_sale(alt, {"document": document_id, "item": item_id, "offer": offer})
        transactions = purchase["state"]["loyalty_transactions"]
        certificate = offer["certificate"]
        if offer.get("extra_certificates"):
            fail("Покупка оплачена несколькими сертификатами: восстановление только вручную.")
        if certificate:
            ids = results.get(3, {}).get("transaction_ids", [])
            if not ids or {r["id"] for r in transactions} != set(ids) or any(r.get("type_id") != 8 or r.get("loyalty_certificate_id") != certificate["id"] or r.get("document_id") != document_id for r in transactions) or sum(integer(r["amount"], positive=True) for r in transactions) != certificate["amount"]:
                fail("Оплата сертификатом не совпала с журналом.")
            cards = (await client_loyalty(alt, appt.client_id, certificate_statuses=["created", "active", "expired", "redeemed"]))["certificates"]
            matches = [c for c in cards if c["id"] == certificate["id"]]
            if len(matches) != 1 or integer(matches[0]["balance"]) != certificate["before"] - certificate["amount"]:
                fail("Остаток использованного сертификата изменился.")
        elif transactions:
            fail("Обнаружен не предусмотренный планом платёж лояльности.")
        cash_rows = purchase["state"]["payment_transactions"]
        all_ids = set()
        for index, payment in enumerate(offer["payments"], 4):
            ids = results.get(index, {}).get("transaction_ids", [])
            rows = [r for r in cash_rows if r["id"] in ids]
            if not ids or len(rows) != len(ids) or all_ids.intersection(ids) or any(r.get("account_id") != payment["method"]["account_id"] or r.get("document_id") != document_id for r in rows) or sum(integer(r["amount"], positive=True) for r in rows) != payment["amount"]:
                fail("Наличные или перевод не совпали с журналом покупки.")
            all_ids.update(ids)
        if {r["id"] for r in cash_rows} != all_ids:
            fail("В покупке есть дополнительные денежные операции.")
        finance = await financial_context(alt, raw, member_id, offer["debt"], plan.reported_prepayment)
        if finance.get("purchase_document") != document_id or finance.get("purchase_item") != item_id or finance["debt"] != offer["debt"]:
            fail("Долг относится к другой покупке или отличается от плана.")
        sale = await alt._sale(quote["document"])
        if sale["state"]["payment_transactions"]:
            fail("Текущий сеанс содержит дополнительные денежные оплаты.")
        payment = {"kind": "pay_membership", "method": {"slug": "loyalty_abonement", "loyalty_abonement_id": member_id},
                   "before": offer["total"], "total": offer["total"], "amount": quote["due"]}
        balance = verify_membership_redemption(payment, sale, sale["state"]["loyalty_transactions"], quote["document"])
        previous = copy.deepcopy(sale)
        previous["state"]["loyalty_transactions"] = []
        previous["state"]["items"][0]["cost_to_pay_total"] = quote["due"]
        if state_fingerprint(previous) != quote["state"]:
            fail("Помимо списания изменилась исходная услуга.")
        target = quote["next"]
        dt = datetime.fromisoformat(target["dt"])
        alt._next_services = await alt._booking_services([s["id"] for s in appt.services], plan.steps[-1].args["service"])
        alt._technical_break = target["technical_break"]
        if [{"id": s["id"], "price": s["price"]} for s in alt._next_services] != target["services"] or alt._booking_duration(target["staff"]) != target["duration"]:
            fail("Услуги или длительность следующей записи изменились.")
        staff = await alt.team_members()
        if target["staff"] not in staff:
            fail("Подтверждённый мастер недоступен.")
        if target["waiting"]:
            if not alt.is_waiting_list(staff[target["staff"]]):
                fail("Подтверждённый сотрудник не является листом ожидания.")
        elif target["staff"] not in await alt.working_masters(dt.date()) or not await alt.is_master_free(target["staff"], plan.steps[-1].args["service"], dt):
            fail("Подтверждённое следующее окно занято.")
        if any(a.client_id == plan.client_id and a.dt == dt and a.attendance != -1 for a in await alt.list_appointments(dt.date())):
            fail("Следующая запись уже существует. Вторую не создаю.")
        if not apply:
            return {"balance": balance, "debt": finance["debt"], "next": dt.isoformat(), "staff": target["staff"]}
        prepared = Prepared(target["staff"], plan.steps[-1].args["service"], dt, target["waiting"], quote={"financial_context": finance})
        alt._closing = {"appointment": appt, "source": quote["source"], "sale": sale, "document": quote["document"],
                        "payments": [payment], "next_index": 1, "prepared": prepared, "duration": target["duration"]}
        with store.db:
            journal()
            store.db.execute("UPDATE executions SET state='recovering' WHERE location=? AND appointment=? AND state='needs_review'", (alt.location_id, appt.id))
            store.db.execute("INSERT INTO events VALUES (?,?,?,?,?)", (alt.location_id, appt.id, number, "pay_membership", "done"))
            result = {"document": quote["document"], "transaction_ids": [r["id"] for r in sale["state"]["loyalty_transactions"]], "reconciled": True}
            store.db.execute("INSERT INTO execution_results VALUES (?,?,?,?) ON CONFLICT(location,appointment,step) DO UPDATE SET body=excluded.body", (alt.location_id, appt.id, number, json.dumps(result)))
        return await execute_prepared_steps(plan, alt, store, appt, prepared, start_number=number + 1, initial_balance=balance,
                                            completed=["✅ Продажа и оплаты покупки проверены: повторно не проводились.", f"✅ Первый сеанс уже списан: ост {balance}, долг {finance['debt']}."])
    finally:
        alt._request = original
