"""Ручная сверка единственного списания абонемента и завершение подтверждённой записи.

Не вызывается ботом автоматически. Оплата и повторное списание запрещены на уровне
транспорта: после сверки допускается только создание уже подтверждённой следующей записи.
"""
import copy
import json
from datetime import date, datetime

from altegio import Prepared
from financial_context import financial_context
from rules import Plan, Step
from visit_closing import fail, source_fingerprint, state_fingerprint, verify_membership_redemption


def _confirmed_plan(store, key, owner, chat):
    row = store.db.execute("SELECT body FROM plans WHERE id=? AND owner=? AND chat=? AND state='claimed'", (key, owner, chat)).fetchone()
    if not row:
        fail("Нет личного подтверждения этого плана.")
    body = json.loads(row[0])
    body["visit_date"] = date.fromisoformat(body["visit_date"])
    for step in body["steps"]:
        if step["kind"] == "create_next":
            step["args"]["dt"] = datetime.fromisoformat(step["args"]["dt"])
    body["steps"] = [Step(**step) for step in body["steps"]]
    return Plan(**body)


async def recover_membership_booking(store, alt, key, owner, chat, *, apply=False):
    plan = _confirmed_plan(store, key, owner, chat)
    quote = plan.execution_quote
    if not quote or plan.location_id != alt.location_id or [step.kind for step in plan.steps] != ["pay_membership", "mark_attended", "create_next"]:
        fail("Этот тип незавершённого плана требует отдельной ручной проверки.")
    state = store.db.execute("SELECT state FROM executions WHERE location=? AND appointment=?", (plan.location_id, plan.appointment_id)).fetchone()
    events = store.db.execute("SELECT step,kind,state FROM events WHERE location=? AND appointment=? ORDER BY rowid", (plan.location_id, plan.appointment_id)).fetchall()
    if not state or state[0] != "needs_review" or events != [(1, "pay_membership", "started")]:
        fail("Журнал уже изменён или есть другие начатые шаги. Повтор восстановления запрещён.")
    original_request = alt._request
    wrote = False

    async def guarded(method, path, **kwargs):
        nonlocal wrote
        if method == "GET":
            return await original_request(method, path, **kwargs)
        expected = quote["next"]
        body = kwargs.get("json", {})
        if (not apply or wrote or method != "POST" or path != f"/locations/{alt.location_id}/appointments"
                or body.get("client") != {"id": plan.client_id} or body.get("staff_id") != expected["staff"]
                or body.get("datetime") != expected["dt"] or body.get("attendance") != 0):
            fail("Восстановление не разрешает оплаты, списания или другую запись.")
        wrote = True
        return await original_request(method, path, **kwargs)

    alt._request = guarded
    try:
        raw = await alt._raw_record(plan.appointment_id)
        appt = alt._appointment(raw)
        if appt.client_id != plan.client_id or appt.attendance != 1 or source_fingerprint(raw) != quote["source"]:
            fail("Текущий визит отличается от лично подтверждённого плана.")
        await alt._single_visit(appt.id)
        sale = await alt._sale(quote["document"])
        if sale["state"]["payment_transactions"] or len(quote["payments"]) != 1:
            fail("Есть дополнительные денежные операции. Требуется ручная сверка.")
        payment = quote["payments"][0]
        transactions = sale["state"]["loyalty_transactions"]
        balance = verify_membership_redemption(payment, sale, transactions, quote["document"])
        before = copy.deepcopy(sale)
        before["state"]["loyalty_transactions"] = []
        before["state"]["items"][0]["cost_to_pay_total"] = quote["due"]
        if state_fingerprint(before) != quote["state"]:
            fail("Кроме списания изменился состав визита. Требуется ручная сверка.")
        finance = await financial_context(alt, raw, payment["method"]["loyalty_abonement_id"], plan.reported_debt, plan.reported_prepayment)
        target = quote["next"]
        dt = datetime.fromisoformat(target["dt"])
        alt._next_services = await alt._booking_services([service["id"] for service in appt.services], plan.steps[-1].args["service"])
        alt._technical_break = target["technical_break"]
        if [{"id": service["id"], "price": service["price"]} for service in alt._next_services] != target["services"] or alt._booking_duration(target["staff"]) != target["duration"]:
            fail("Услуги, цена или длительность следующей записи изменились.")
        staff = await alt.team_members()
        if target["staff"] not in staff:
            fail("Подтверждённый мастер больше недоступен.")
        if target["waiting"]:
            if not alt.is_waiting_list(staff[target["staff"]]):
                fail("Подтверждённый сотрудник не является листом ожидания.")
        elif target["staff"] not in await alt.working_masters(dt.date()) or not await alt.is_master_free(target["staff"], plan.steps[-1].args["service"], dt):
            fail("Подтверждённое окно занято. Выбор другого времени без подтверждения запрещён.")
        template = plan.steps[-1].args["comment_template"]
        # Применяем уточнённый пользователем формат также к старому подтверждённому плану.
        if template.startswith("{balance}"):
            template = "ост " + template
        from closing_policy import finished_membership
        comment = finished_membership(template.replace("{balance}", balance))
        manifest = {"balance": balance, "debt": finance["debt"], "next_at": dt.isoformat(), "staff_id": target["staff"], "comment": comment}
        if not apply:
            return manifest
        with store.db:
            changed = store.db.execute("UPDATE executions SET state='recovering' WHERE location=? AND appointment=? AND state='needs_review'", (alt.location_id, appt.id)).rowcount
            if changed != 1:
                fail("Восстановление уже запущено другим процессом.")
        try:
            store.event(alt.location_id, appt.id, 1, "pay_membership", "done")
            store.result(alt.location_id, appt.id, 1, {"document": quote["document"], "transaction_ids": [row["id"] for row in transactions], "reconciled": True})
            prepared = Prepared(target["staff"], plan.steps[-1].args["service"], dt, target["waiting"])
            alt._closing = {"appointment": appt, "source": quote["source"], "sale": sale, "document": quote["document"],
                            "payments": [payment], "next_index": 1, "prepared": prepared, "duration": target["duration"]}
            store.event(alt.location_id, appt.id, 2, "mark_attended", "started")
            await alt.mark_attended(appt)  # Уже «пришла»: только проверка чтением; POST запрещён guarded.
            store.event(alt.location_id, appt.id, 2, "mark_attended", "done")
            store.event(alt.location_id, appt.id, 3, "create_next", "started")
            await alt.create_appointment(appt, prepared.team_member_id, prepared.service, dt, comment, "waiting")
            store.result(alt.location_id, appt.id, 3, alt.last_result)
            store.event(alt.location_id, appt.id, 3, "create_next", "done")
            store.finish(alt.location_id, appt.id, "done")
            return dict(manifest, next_appointment_id=alt.last_result["next_appointment_id"])
        except Exception:
            store.finish(alt.location_id, appt.id, "needs_review")
            raise
    finally:
        alt._request = original_request


async def reconcile_existing_booking(store, alt, key, owner, chat):
    """После неопределённого ответа создания: только GET и сверка локального журнала."""
    plan = _confirmed_plan(store, key, owner, chat)
    quote = plan.execution_quote
    state = store.db.execute("SELECT state FROM executions WHERE location=? AND appointment=?", (alt.location_id, plan.appointment_id)).fetchone()
    events = store.db.execute("SELECT step,kind,state FROM events WHERE location=? AND appointment=? ORDER BY rowid", (alt.location_id, plan.appointment_id)).fetchall()
    expected = [(1, "pay_membership", "started"), (1, "pay_membership", "done"),
                (2, "mark_attended", "started"), (2, "mark_attended", "done"), (3, "create_next", "started")]
    if not quote or plan.location_id != alt.location_id or not state or state[0] != "needs_review" or events != expected:
        fail("Журнал не соответствует неопределённому созданию следующей записи.")
    original_request = alt._request
    async def only_get(method, path, **kwargs):
        if method != "GET":
            fail("При сверке существующей записи любые изменения Altegio запрещены.")
        return await original_request(method, path, **kwargs)
    alt._request = only_get
    try:
        raw = await alt._raw_record(plan.appointment_id)
        if raw.get("attendance") != 1 or source_fingerprint(raw) != quote["source"]:
            fail("Текущий визит изменился; требуется отдельная сверка.")
        sale = await alt._sale(quote["document"])
        if sale["state"]["payment_transactions"]:
            fail("Есть дополнительные денежные операции.")
        payment = quote["payments"][0]
        balance = verify_membership_redemption(payment, sale, sale["state"]["loyalty_transactions"], quote["document"])
        finance = await financial_context(alt, raw, payment["method"]["loyalty_abonement_id"], plan.reported_debt, plan.reported_prepayment)
        dt = datetime.fromisoformat(quote["next"]["dt"])
        records = await alt.list_appointments(dt.date())
        matches = [a for a in records if a.client_id == plan.client_id and a.dt == dt and not a.deleted]
        if len(matches) != 1:
            fail("Не найдена единственная уже созданная следующая запись. Новую не создаю.")
        created_raw = await alt._raw_record(matches[0].id)
        created = alt._appointment(created_raw)
        template = plan.steps[-1].args["comment_template"]
        if template.startswith("{balance}"):
            template = "ост " + template
        from closing_policy import finished_membership
        comment = finished_membership(template.replace("{balance}", balance))
        if (created.team_member_id != quote["next"]["staff"] or created.attendance != 0
                or created_raw.get("comment") != comment or created_raw.get("seance_length") != quote["next"]["duration"]
                or sorted((s["id"], s["price"]) for s in created.services) != sorted((s["id"], s["price"]) for s in quote["next"]["services"])):
            fail("У существующей следующей записи другие параметры. Изменения запрещены.")
        store.result(alt.location_id, plan.appointment_id, 3, {"next_appointment_id": created.id, "reconciled": True})
        store.event(alt.location_id, plan.appointment_id, 3, "create_next", "done")
        store.finish(alt.location_id, plan.appointment_id, "done")
        return {"next_appointment_id": created.id, "next_at": dt.isoformat(), "balance": balance, "debt": finance["debt"], "comment": comment}
    finally:
        alt._request = original_request
