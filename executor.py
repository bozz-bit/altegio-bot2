"""После подтверждения: все проверки до изменений, затем шаги с журналом."""
import logging
import re

from altegio import Altegio
from rules import Plan
from storage import Store

KINDS = {"set_promo", "pay_deposit", "pay_account", "pay_membership", "create_certificate", "mark_attended", "create_next"}


async def execute(plan: Plan, alt: Altegio, store: Store) -> str:
    if plan.location_id != alt.location_id:
        return "Филиал плана не совпадает с подключением Altegio. Ничего не выполнено."
    if plan.questions or not plan.steps:
        return "Нужны уточнения. Ничего не выполнено."
    kinds = [s.kind for s in plan.steps]
    if any(k not in KINDS for k in kinds) or kinds[-2:] != ["mark_attended", "create_next"] or kinds.count("create_next") != 1 or kinds.count("mark_attended") != 1:
        return "Некорректный план. Ничего не выполнено."
    try:
        appt = await alt.find_appointment(plan.client, plan.visit_date, plan.time)
        prepared = await alt.prepare_execution(appt, plan)
        next_step = plan.steps[-1]
        if prepared.dt != next_step.args["dt"] or prepared.service != next_step.args["service"] or prepared.team_member_id <= 0:
            raise ValueError("Некорректный результат подготовки.")
    except Exception as exc:
        logging.warning("Preflight stopped: %s", type(exc).__name__)
        return "Проверка Altegio не пройдена: проверьте подключение API, запись, баланс и доступность следующей записи. Ничего не изменено."

    if not store.begin_execution(alt.location_id, appt.id):
        return "Эту запись уже начали обрабатывать. Автоматический повтор запрещён; проверьте журнал и Altegio."
    done, balance = [], ""
    try:
        for number, step in enumerate(plan.steps, 1):
            store.event(alt.location_id, appt.id, number, step.kind, "started")
            args, text = step.args, step.text
            if step.kind == "set_promo":
                await alt.set_promo_prices(appt, args["price"])
            elif step.kind == "pay_deposit":
                await alt.pay_with_deposit(appt, args["amount"])
            elif step.kind == "pay_account":
                await alt.pay_with_account(appt, args["method"], args["amount"])
            elif step.kind == "pay_membership":
                balance = await alt.pay_with_membership(appt)
                if not isinstance(balance, str) or not re.fullmatch(r"\d+/\d+", balance):
                    raise ValueError("API не вернул остаток абонемента.")
            elif step.kind == "create_certificate":
                await alt.create_certificate(appt.client_id, args["amount"], args["method"])
            elif step.kind == "mark_attended":
                await alt.mark_attended(appt)
            elif step.kind == "create_next":
                comment = args["comment_template"].replace("{balance}", balance).strip()
                await alt.create_appointment(appt, prepared.team_member_id, prepared.service, prepared.dt, comment, "waiting")
                if prepared.uses_waiting_list:
                    text += " (мастер занят: Лист ожидания)"
            store.event(alt.location_id, appt.id, number, step.kind, "done")
            done.append("✅ " + text)
        store.finish(alt.location_id, appt.id, "done")
    except Exception as exc:
        logging.warning("Execution stopped on %s: %s", step.kind, type(exc).__name__)
        store.finish(alt.location_id, appt.id, "needs_review")
        done.append(f"❌ Остановился на шаге {number}: {step.text}")
        done.append("Результат этого шага может быть неизвестен. Проверьте Altegio и журнал; автоматически повторять нельзя.")
    return "\n".join(done)
