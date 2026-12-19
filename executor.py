"""После подтверждения: все проверки до изменений, затем шаги с журналом."""
import logging
import re

from altegio import Altegio, AltegioError, Appointment, same_name
from rules import Plan
from storage import Store

KINDS = {"set_promo", "pay_deposit", "pay_account", "pay_membership", "create_certificate", "mark_attended", "create_next",
         "create_membership_document", "sell_membership", "pay_purchase_certificate", "pay_purchase_account", "pay_membership_topup_account"}
KINDS |= {'add_visit_membership','add_visit_topup_certificates','redeem_visit_membership',
          'pay_visit_certificate','pay_visit_account','apply_visit_topup_certificates','pay_visit_deposit'}


async def prepare_plan(plan: Plan, alt: Altegio, *, store=None) -> list[str]:
    """Проверить конкретные кассу/абонемент и следующее окно до подтверждения."""
    if plan.questions or not plan.steps or plan.location_id != alt.location_id:
        raise AltegioError("План не готов к проверке Altegio.")
    appt = await alt.get_appointment(plan.appointment_id) if plan.appointment_id else await alt.find_appointment(plan.client, plan.visit_date, plan.time)
    if appt.dt.date() != plan.visit_date or appt.dt.strftime("%H:%M") != plan.time or not same_name(appt.client_name, plan.client) or (plan.client_id is not None and plan.client_id != appt.client_id):
        raise AltegioError("Запись клиента изменилась. Пришлите отчёт заново.")
    appt = await alt.validate_actionable(appt)
    if store:
        from bonus_balances import load_known_bonuses
        load_known_bonuses(store,alt,appt.client_id,plan.execution_quote)
    if appt.client_id == 0:
        plan.skip_next_reason = "unlinked_client"
        plan.steps = [step for step in plan.steps if step.kind != 'create_next']
    prepared = await alt.prepare_execution(appt, plan, preview=True)
    if store:
        from bonus_balances import remember_bonuses
        remember_bonuses(store,alt,appt.client_id,prepared.quote)
    if plan.skip_next_reason:
        plan.appointment_id, plan.client_id = appt.id, appt.client_id
        plan.execution_quote = prepared.quote
        return prepared.summary
    next_step = plan.steps[-1]
    if next_step.args.get("auto_time"):
        next_step.args["dt"] = prepared.dt
        next_step.text = (f"Следующая запись {prepared.dt:%d.%m.%Y %H:%M}: {next_step.args['service'] or ('выбранные обычные услуги' if plan.selected_next_service_ids else 'та же услуга')}, «ожидает»; "
                          f"время подобрано автоматически с 09:00; комментарий: {next_step.args['comment_template'] or 'пустой'}")
    plan.appointment_id, plan.client_id = appt.id, appt.client_id
    plan.execution_quote = prepared.quote
    if prepared.quote:
        memberships = [p for p in prepared.quote["payments"] if p["kind"] == "pay_membership"]
        if len(memberships) == 1:
            payment = memberships[0]
            next_step.text = next_step.text.replace("{balance}", f"{payment['before'] - 1}/{payment['total']}")
        if prepared.quote.get("purchase"):
            purchase = prepared.quote["purchase"]
            next_step.text = next_step.text.replace("{balance}", f"{purchase['total'] - 1}/{purchase['total']}")
        if prepared.quote.get('topup'):
            topup=prepared.quote['topup']
            next_step.text=next_step.text.replace('{balance}',f"{topup['before']-1}/{topup['total']}")
    return prepared.summary


async def execute(plan: Plan, alt: Altegio, store: Store, *, before_write=None) -> str:
    if plan.location_id != alt.location_id:
        return "Филиал плана не совпадает с подключением Altegio. Ничего не выполнено."
    if plan.questions or not plan.steps:
        return "Нужны уточнения. Ничего не выполнено."
    kinds = [s.kind for s in plan.steps]
    from booking_policy import skip_reason
    closing_only=bool(plan.skip_next_reason)
    valid_ending = (kinds[-1:] == ['mark_attended'] and 'create_next' not in kinds) if closing_only else (kinds[-2:] == ['mark_attended', 'create_next'] and kinds.count('create_next') == 1)
    if any(k not in KINDS for k in kinds) or not valid_ending or kinds.count("mark_attended") != 1:
        return "Некорректный план. Ничего не выполнено."
    try:
        if plan.appointment_id is not None:
            appt = await alt.get_appointment(plan.appointment_id)
            if appt.client_id != plan.client_id or appt.dt.date() != plan.visit_date or appt.dt.strftime("%H:%M") != plan.time or not same_name(appt.client_name, plan.client):
                raise ValueError("Выбранная запись изменилась.")
        else:
            appt = await alt.find_appointment(plan.client, plan.visit_date, plan.time)
        if store.db.execute("SELECT 1 FROM sqlite_master WHERE name='visit_price_changes'").fetchone():
            pending=store.db.execute("SELECT 1 FROM visit_price_changes WHERE location=? AND appointment=? AND state<>'verified'",(alt.location_id,appt.id)).fetchone()
            if pending:
                return 'Исправление цены ещё не сверено. Оплата и списание запрещены до проверки.'
        appt = await alt.validate_actionable(appt)
        from bonus_balances import load_known_bonuses,remember_bonuses
        load_known_bonuses(store,alt,appt.client_id,plan.execution_quote)
        prepared = await alt.prepare_execution(appt, plan)
        remember_bonuses(store,alt,appt.client_id,prepared.quote)
        next_step = plan.steps[-1]
        if closing_only:
            expected=skip_reason(alt.location_id,guest=appt.client_id==0,self_booking=plan.client_self_booking,missing_date=plan.next_date_missing)
            if not expected or plan.skip_next_reason!=expected or (prepared.quote or {}).get('skip_next_reason')!=expected:
                raise ValueError('Режим без следующей записи не подтверждён Altegio.')
        elif prepared.dt != next_step.args["dt"] or prepared.service != next_step.args["service"] or prepared.team_member_id <= 0:
            raise ValueError("Некорректный результат подготовки.")
    except AltegioError as exc:
        return str(exc) + " Ничего не изменено."
    except Exception as exc:
        logging.warning("Preflight stopped: %s", type(exc).__name__)
        return "Проверка Altegio не пройдена: проверьте подключение API, запись, баланс и доступность следующей записи. Ничего не изменено."

    if before_write is not None and not before_write():
        return 'Автозакрытие приостановлено до начала изменений. Ничего не выполнено.'
    if not store.begin_execution(alt.location_id, appt.id):
        return "Эту запись уже начали обрабатывать. Автоматический повтор запрещён; проверьте журнал и Altegio."
    return await execute_prepared_steps(plan, alt, store, appt, prepared)


async def execute_prepared_steps(plan, alt, store, appt, prepared, *, start_number=1, completed=(), initial_balance=""):
    """Только после обычной подготовки/захвата журнала либо отдельной ручной сверки."""
    done, balance = list(completed), initial_balance
    try:
        for number, step in enumerate(plan.steps[start_number - 1:], start_number):
            alt.last_result = None
            store.event(alt.location_id, appt.id, number, step.kind, "started")
            args, text = step.args, step.text
            if step.kind in ('add_visit_membership','add_visit_topup_certificates','redeem_visit_membership','pay_visit_certificate','pay_visit_account','apply_visit_topup_certificates','pay_visit_deposit'):
                from visit_checkout import add_products, redeem, pay_certificate, pay_account, apply_topup, pay_deposit
                if step.kind in ('add_visit_membership','add_visit_topup_certificates'):
                    await add_products(alt,appt)
                elif step.kind=='redeem_visit_membership':
                    balance=await redeem(alt,appt)
                elif step.kind=='pay_visit_certificate':
                    await pay_certificate(alt,appt)
                elif step.kind=='pay_visit_account':
                    await pay_account(alt,appt,args)
                elif step.kind=='pay_visit_deposit':
                    await pay_deposit(alt,appt,args)
                else:
                    await apply_topup(alt,appt)
            elif step.kind == 'pay_membership_topup_account':
                from membership_topup import pay
                await pay(alt,appt,args)
            elif step.kind in {"create_membership_document", "sell_membership", "pay_purchase_certificate", "pay_purchase_account"}:
                from membership_purchase import document, sell, pay
                if not plan.membership_purchase:
                    raise AltegioError("Не подготовлен сценарий покупки абонемента.")
                if step.kind == "create_membership_document":
                    await document(alt, appt)
                elif step.kind == "sell_membership":
                    await sell(alt, appt)
                else:
                    await pay(alt, appt, certificate=step.kind == "pay_purchase_certificate", args=args)
            elif step.kind == "set_promo":
                await alt.set_promo_prices(appt, args["price"])
            elif step.kind == "pay_deposit":
                await alt.pay_with_deposit(appt, args["amount"])
                if any(p['kind']=='pay_deposit' and p['method'].get('slug')=='loyalty_certificate' for p in (prepared.quote or {}).get('payments',[])):
                    text=f'Списать с сертификата {args["amount"]:,}'.replace(',', ' ')
            elif step.kind == "pay_account":
                await alt.pay_with_account(appt, args["method"], args["amount"])
            elif step.kind == "pay_membership":
                if plan.membership_topup:
                    from membership_topup import prepare_redemption as prepare_topup_redemption
                    await prepare_topup_redemption(alt,appt)
                if plan.membership_purchase:
                    from membership_purchase import prepare_redemption
                    await prepare_redemption(alt, appt)
                balance = await alt.pay_with_membership(appt)
                if not isinstance(balance, str) or not re.fullmatch(r"\d+/\d+", balance):
                    raise ValueError("API не вернул остаток абонемента.")
            elif step.kind == "create_certificate":
                await alt.create_certificate(appt.client_id, args["amount"], args["method"])
            elif step.kind == "mark_attended":
                if getattr(alt,'_visit_checkout',None):
                    from visit_checkout import finish
                    await finish(alt,appt)
                await alt.mark_attended(appt)
            elif step.kind == "create_next":
                from closing_policy import finished_membership
                comment = finished_membership(args["comment_template"].replace("{balance}", balance).strip())
                await alt.create_appointment(appt, prepared.team_member_id, prepared.service, prepared.dt, comment, "waiting")
                if prepared.uses_waiting_list:
                    text += " (нет мастера в расписании: Лист ожидания)"
                elif prepared.overbook:
                    text += " (свободного окна нет: записано к мастеру по расписанию поверх занятого времени)"
                text=text.replace('{balance}',balance)
                from closing_policy import finished_membership
                text=finished_membership(text)
            store.event(alt.location_id, appt.id, number, step.kind, "done")
            if alt.last_result:
                store.result(alt.location_id, appt.id, number, alt.last_result)
            done.append("✅ " + text)
        store.finish(alt.location_id, appt.id, "done")
        topup=(prepared.quote or {}).get('topup') or {}
        if topup.get('excess'):
            done.append(f'ℹ️ Переплата {topup["excess"]} сохранена на сертификатах.')
        if plan.skip_next_reason == 'unlinked_client':
            if (prepared.quote or {}).get('missing_phone'):
                done.append('ℹ️ Номер телефона не указан. Следующая запись не создавалась.')
            else:
                done.append('ℹ️ У записи нет привязанной карточки клиента. Следующая запись не создавалась.')
        elif plan.skip_next_reason=='location_policy':
            done.append('ℹ️ По правилу филиала следующая запись не создавалась.')
        elif plan.skip_next_reason=='client_self_booking':
            done.append('ℹ️ Клиент запишется сам. Следующая запись не создавалась.')
        elif plan.skip_next_reason=='no_next_date':
            done.append('ℹ️ Дата следующего визита не указана. Следующая запись не создавалась.')
    except Exception as exc:
        if alt.last_result:
            try:
                store.result(alt.location_id, appt.id, number, alt.last_result)
            except Exception:
                logging.warning("Could not persist partial step result")
        logging.warning("Execution stopped on %s: %s%s", step.kind, type(exc).__name__, f": {exc}" if isinstance(exc, AltegioError) else "")
        store.finish(alt.location_id, appt.id, "needs_review")
        done.append(f"❌ Остановился на шаге {number}: {step.text}")
        if isinstance(exc, AltegioError):
            done.append("Причина: " + str(exc))
        done.append("Результат этого шага может быть неизвестен. Проверьте Altegio и журнал; автоматически повторять нельзя.")
    return "\n".join(done)


async def execute_no_show(expected: Appointment, alt: Altegio, store: Store, *, before_write=None) -> str:
    if expected.location_id != alt.location_id:
        return "Филиал записи не совпадает. Ничего не выполнено."
    try:
        current = await alt.prepare_no_show(expected)
    except AltegioError as exc:
        return str(exc)
    except Exception:
        return "Не удалось проверить запись Altegio. Статус не изменён."
    if before_write is not None and not before_write():
        return 'Обработка даты приостановлена до начала изменений. Статус не изменён.'
    if not store.begin_execution(alt.location_id, current.id):
        return "Эту запись уже обрабатывали. Проверьте результат в Altegio; автоматический повтор запрещён."
    try:
        store.event(alt.location_id, current.id, 1, "no_show", "started")
        await alt.mark_no_show(current)
        store.event(alt.location_id, current.id, 1, "no_show", "done")
        store.finish(alt.location_id, current.id, "done")
        return "✅ В Altegio установлен и проверен статус «не пришёл»."
    except Exception as exc:
        logging.warning("No-show outcome requires review: %s", type(exc).__name__)
        store.finish(alt.location_id, current.id, "needs_review")
        return "Результат изменения статуса не подтверждён. Проверьте Altegio вручную; автоматически повторять нельзя."
