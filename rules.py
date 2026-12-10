"""Проверки и план. Этот модуль не вызывает ИИ или Altegio."""
from dataclasses import dataclass, field
from datetime import date, datetime
import re

from pydantic import ValidationError

from schemas import Payment, Report
from booking_policy import skip_reason,booking_only_question,debt_only_question
from closing_policy import debt_suffix, meaningful_prepayment, minimum_opening_payment

PROMO_MIN_PLEDGE = 200_000
QUESTION_LANGUAGE_FALLBACK = "Не удалось однозначно разобрать часть отчёта. Уточните смысл сумм и условия оплаты текущего визита."


def russian_questions(questions: list[str]) -> list[str]:
    """Не показываем чужой язык даже при нарушении моделью языковой инструкции.

    Это защитная проверка, а не перевод: смысл неоднозначного отчёта не додумываем.
    """
    result = []
    for question in questions:
        has_russian = re.search(r"[А-Яа-яЁё]", question)
        has_east_asian = re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\U00020000-\U0003134f]", question)
        if has_russian and not has_east_asian:
            result.append(question)
        elif QUESTION_LANGUAGE_FALLBACK not in result:
            result.append(QUESTION_LANGUAGE_FALLBACK)
    return result


@dataclass
class Step:
    kind: str
    text: str
    args: dict = field(default_factory=dict)


@dataclass
class Plan:
    client: str
    time: str
    visit_date: date
    steps: list[Step] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    location_id: int | None = None
    appointment_id: int | None = None
    client_id: int | None = None
    reported_services: list[dict] = field(default_factory=list)
    execution_quote: dict | None = None
    reported_debt: int | None = None
    reported_prepayment: int | None = None
    unsupported_operation: str | None = None
    membership_purchase: dict | None = None
    membership_topup: dict | None = None
    membership_advance: dict | None = None
    selected_membership_id: int | None = None
    # Operator-only selections; the AI Report schema does not accept these fields.
    selected_certificate_id: int | None = None
    selected_next_service_ids: list[int] | None = None
    approved_service_debt: dict | None = None
    skip_next_reason: str | None = None
    service_description: str | None = None
    client_self_booking: bool = False
    membership_session_is_clinic: bool = False
    next_date_missing: bool = False


def money(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def norm_time(t: str) -> str:
    return datetime.strptime(t, "%H:%M").strftime("%H:%M")


def next_datetime(nv: dict, today: date) -> datetime:
    """Без года — ближайшая календарная дата, включая сегодня; учитываем 29 февраля."""
    hour, minute = map(int, norm_time(nv.get("time") or "09:00").split(":"))
    years = [nv["year"]] if nv.get("year") else range(today.year, today.year + 9)
    if nv.get('year')==today.year and today.month>=10 and nv['month']<=3:
        try:
            if date(today.year,nv['month'],nv['day'])<today:years=[today.year+1]
        except ValueError:pass
    for year in years:
        try:
            dt = datetime(year, nv["month"], nv["day"], hour, minute)
        except ValueError:
            continue
        if dt.date() >= today:
            return dt
    raise ValueError("Уточните дату следующего визита: она неверна или уже прошла.")


def build_plan(p: dict, today: date, location_id: int = 1309808, *, skip_next=False,self_booking=False) -> Plan:
    plan = Plan("", "", today, location_id=location_id)
    plan.client_self_booking=bool(self_booking)
    if type(location_id) is not int or location_id <= 0:
        plan.questions.append("Выберите филиал перед обработкой отчёта.")
        return plan
    try:
        r = Report.model_validate(p)
    except ValidationError as exc:
        fields = sorted({".".join(map(str, e["loc"])) or "отчёт" for e in exc.errors()})
        plan.questions.append("Уточните отсутствующие или некорректные поля: " + ", ".join(fields))
        return plan

    plan.next_date_missing = r.next_visit is None
    plan.skip_next_reason=skip_reason(location_id,guest=skip_next,self_booking=plan.client_self_booking,missing_date=plan.next_date_missing)
    skip_next=bool(plan.skip_next_reason)
    r.prepayment_left = meaningful_prepayment(r.prepayment_left)

    plan.client = r.client.strip() if r.client else ""
    plan.reported_services = [service.model_dump() for service in r.main_services]
    plan.service_description = r.service_description
    plan.reported_debt, plan.reported_prepayment = r.debt, r.prepayment_left
    plan.time = norm_time(r.time) if r.time else ""
    q = plan.questions
    q.extend(russian_questions([question for question in r.questions
        if not (skip_next and booking_only_question(question))
        and not (r.membership_visit and not r.membership_purchase and debt_only_question(question))]))
    if not plan.client:
        q.append("Укажите имя клиента.")
    if not plan.time:
        q.append("Укажите время текущего визита. Время следующей записи его не заменяет.")
    if r.report_date:
        rd = r.report_date
        try:
            if rd.year:
                plan.visit_date = date(rd.year, rd.month, rd.day)
            else:
                candidates = []
                for year in range(today.year - 8, today.year + 1):
                    try:
                        candidates.append(date(year, rd.month, rd.day))
                    except ValueError:
                        continue
                plan.visit_date = max(d for d in candidates if d <= today)
            if plan.visit_date > today:
                q.append("Дата закрываемого визита ещё не наступила. Уточните дату отчёта.")
        except ValueError:
            q.append("Уточните дату отчёта: такой даты нет в календаре.")

    paid_new = sum(x.amount for x in r.payments)
    cost = sum(s.price for s in r.main_services)
    methods = {x.method for x in r.payments}
    if (r.pledge and not r.membership_visit and r.main_services and len(methods) == 1
            and r.pledge_method in (None, *methods) and paid_new == cost - r.deposit_used + r.pledge and cost > r.deposit_used):
        # «Оплата 670 000 нал» = акция 371 000 + залог 299 000 одним способом: делим на услугу и залог.
        method = next(iter(methods))
        r.payments = [Payment(method=method, amount=cost - r.deposit_used)]
        r.pledge_method = method
        if r.total is None:
            r.total = paid_new
        paid_new = cost - r.deposit_used
    if r.membership_topup:
        return topup_plan(plan, r, today, skip_next=skip_next)
    if r.membership_purchase:
        return purchase_plan(plan, r, today,skip_next=skip_next)
    if r.membership_visit and r.pledge:
        return advance_plan(plan,r,today)
    if r.pledge and not r.membership_visit and (r.promo or r.main_services):
        # Service + prepayment left: the service is paid on the visit and the prepayment becomes a certificate
        # sold inside the visit (owner 2026-12-09: also for regular services, not only promos).
        # From 200 000 a promo price is moved to «+ предоплата …» first (visit_promo), below it stays as is.
        return service_advance_plan(plan,r,today)
    paid_new = sum(x.amount for x in r.payments)
    cost = sum(s.price for s in r.main_services)
    if r.membership_visit:
        if r.main_services or r.deposit_used or r.payments or r.pledge or r.promo:
            q.append("Совмещены абонемент и денежные операции. Уточните, что оплачивается отдельно.")
    elif not r.main_services:
        q.append("Не указаны услуги текущего визита и их стоимость.")
    elif cost != r.deposit_used + paid_new:
        q.append(f"Услуги {money(cost)}, а депозит + оплата услуг = {money(r.deposit_used + paid_new)}. Уточните суммы.")
    monetary = bool(r.main_services or r.deposit_used or r.payments or r.pledge or r.promo)
    if monetary and r.total is None:
        q.append("Укажите «Итого» или «Общ» для проверки сумм.")
    if r.total is not None and r.total != paid_new + r.pledge:
        q.append(f"«Итого» {money(r.total)}, а наличные + перевод за услуги + залог = {money(paid_new + r.pledge)}.")
    if any(x.amount == 0 for x in r.payments):
        q.append("Уточните оплату: указана нулевая сумма.")
    methods = {x.method for x in r.payments}
    pledge_method = r.pledge_method
    if r.pledge and pledge_method is None:
        if len(methods) == 1:
            pledge_method = next(iter(methods))
        else:
            q.append("Чем оплачен залог: наличными или переводом? Укажите отдельно от оплаты услуг.")
    if r.promo and r.pledge:
        if r.pledge < PROMO_MIN_PLEDGE:
            q.append(f"Для акции залог должен быть от {money(PROMO_MIN_PLEDGE)}. Как оформить этот визит?")
        if len(r.main_services) != 1 or cost == 0:
            q.append("Уточните одну акционную услугу и её ненулевую цену.")
    if r.pledge and not r.next_service and not skip_next:
        q.append("Какой комплекс ЛЭ поставить в следующую запись? Например, «1/3» — «ЛЭ Комплекс 1».")
    nv = None
    if skip_next:
        pass  # Нет привязанной карточки: закрываем только текущую запись.
    elif r.next_visit is None:
        q.append("Не указана дата следующей записи.")
    else:
        try:
            nv = next_datetime(r.next_visit.model_dump(), today)
            current = datetime.combine(plan.visit_date, datetime.strptime(plan.time, "%H:%M").time()) if plan.time else None
            if current and nv <= current and r.next_visit.time is not None:
                q.append("Следующая запись должна быть позже закрываемого визита. Уточните дату и время.")
        except ValueError as exc:
            q.append(str(exc))
    if q:
        return plan

    if r.promo and r.pledge:
        plan.steps.append(Step("set_promo", f"Проверить первый визит по акции; обнулить акционную услугу, добавить «+предоплата» {money(cost)}", {"price": cost}))
    if r.deposit_used:
        plan.steps.append(Step("pay_deposit", f"Списать с депозита {money(r.deposit_used)}", {"amount": r.deposit_used}))
    for payment in r.payments:
        label = "наличные" if payment.method == "cash" else "перевод"
        plan.steps.append(Step("pay_account", f"Оплата текущих услуг: {label} {money(payment.amount)}", payment.model_dump()))
    if r.membership_visit:
        plan.steps.append(Step("pay_membership", "Списать один визит с абонемента", {}))
    if r.pledge:
        label = "наличные" if pledge_method == "cash" else "перевод"
        plan.steps.append(Step("create_certificate", f"Оформить сертификат на залог {money(r.pledge)} ({label})", {"amount": r.pledge, "method": pledge_method}))
    plan.steps.append(Step("mark_attended", "Текущий визит: «пришла», комментарий сохранить"))
    if skip_next:
        return plan
    parts = ["ост {balance}"] if r.membership_visit else []
    if debt_suffix(r.debt):
        parts.append(debt_suffix(r.debt).strip())
    if meaningful_prepayment(r.pledge) or r.prepayment_left:
        if r.pledge and r.prepayment_left is not None and r.pledge != r.prepayment_left:
            plan.questions.append("Сумма залога и указанной оставленной предоплаты отличаются. Уточните предоплату.")
            plan.steps.clear()
            return plan
        parts.append(f"пред {r.prepayment_left or r.pledge}")
    comment = " ".join(parts)
    auto_time = r.next_visit.time is None
    when = f"{nv:%d.%m.%Y}: первое свободное окно с 09:00" if auto_time else f"{nv:%d.%m.%Y %H:%M}"
    args = {"dt": nv, "service": r.next_service, "comment_template": comment, "status": "waiting"}
    if auto_time:
        args["auto_time"] = True
    plan.steps.append(Step("create_next", f"Следующая запись {when}: {r.next_service or 'та же услуга'}, «ожидает»; тот же мастер, иначе другой свободный, иначе «Лист ожидания»; комментарий: {comment or 'пустой'}", args))
    return plan


def topup_plan(plan, r, today, *, skip_next=False):
    """Existing sale payment, then exactly one redemption; no new membership."""
    q = plan.questions
    paid = sum(p.amount for p in r.payments)
    if r.membership_purchase or not r.membership_visit:
        q.append('Уточните сценарий: доплата по существующему абонементу и списание сегодняшнего сеанса.')
    if not paid or any(p.amount<=0 for p in r.payments):
        q.append('Укажите сегодняшнюю доплату и её способ: наличные или перевод.')
    if r.main_services or r.promo or r.pledge or r.deposit_used or r.certificate_used:
        q.append('Доплата с дополнительными услугами, депозитом или списанием сертификата требует отдельной проверки.')
    if r.total is not None and r.total != paid:
        q.append(f'«Итого» {money(r.total)}, а сегодняшняя доплата наличными и переводом = {money(paid)}.')
    # Reported debt is context; the selected historical sale provides the exact debt.
    if q:
        return plan
    # Reuse the standard booking/comment/date checks without treating a top-up as service revenue.
    base = r.model_dump()
    base.update(membership_topup=False,membership_purchase=False,payments=[],total=None)
    normal = build_plan(base,today,plan.location_id,skip_next=plan.skip_next_reason=='unlinked_client',self_booking=plan.client_self_booking)
    if normal.questions:
        return normal
    normal.membership_topup = {'title':r.membership_type_name,'total':r.membership_total_visits,
                               'session':r.membership_session,'price':r.membership_price,
                               'debt_before':r.debt_before,'debt':r.debt,
                               'payments':[p.model_dump() for p in r.payments]}
    visit_checkout_steps(normal,'topup')
    return normal


def purchase_plan(plan, report, today,*,skip_next=False):
    """Покупка и первый сеанс. Цены и сертификаты проверяет адаптер до подтверждения."""
    r, q = report, plan.questions
    if r.membership_session not in (None, 1):
        q.append("Продажа нового абонемента возможна с первым сеансом. Для существующего абонемента нужен сценарий доплаты.")
    if not r.payments or any(p.amount <= 0 for p in r.payments):
        q.append("Укажите полученную сегодня оплату абонемента и способ: наличные или перевод.")
    if r.promo or r.pledge or r.deposit_used or r.main_services:
        q.append("Новый абонемент с акцией, залогом или дополнительными услугами требует отдельного отчёта.")
    paid_today = sum(p.amount for p in r.payments)
    # «Итого» may also be the full membership price when certificate + today's money + remaining debt add up to it exactly.
    full_price = r.membership_price is not None and r.debt is not None and r.total == r.membership_price == (r.certificate_used or 0) + paid_today + r.debt
    if r.total is not None and r.total != paid_today and not full_price:
        q.append("«Итого» не совпадает с полученными сегодня наличными и переводом за абонемент.")
    nv = None
    if skip_next:
        pass
    elif not r.next_visit:
        q.append("Не указана дата следующей записи.")
    else:
        try:
            nv = next_datetime(r.next_visit.model_dump(), today)
            if plan.time and r.next_visit.time and nv <= datetime.combine(plan.visit_date, datetime.strptime(plan.time, "%H:%M").time()):
                q.append("Следующая запись должна быть позже текущего визита.")
        except ValueError as exc:
            q.append(str(exc))
    if q:
        return plan
    plan.membership_purchase = {"title": r.membership_type_name, "total": r.membership_total_visits,
                                "price": r.membership_price, "certificate": r.certificate_used,
                                "payments": [p.model_dump() for p in r.payments], "debt": r.debt}
    if r.prepayment_left is not None:
        plan.membership_purchase["prepayment_left"] = r.prepayment_left
    if r.membership_bonus_visits:
        plan.membership_purchase['bonus_visits'] = r.membership_bonus_visits
    plan.steps = [Step("mark_attended", "Текущий визит: «пришла», комментарий сохранить")]
    if skip_next:
        visit_checkout_steps(plan,'purchase')
        return plan
    comment = "ост {balance}" + debt_suffix(r.debt)
    if r.prepayment_left:
        comment += f" пред {r.prepayment_left}"
    args = {"dt": nv, "service": r.next_service, "comment_template": comment, "status": "waiting"}
    if r.next_visit.time is None:
        args["auto_time"] = True
    plan.steps.append(Step("create_next", f"Следующая запись {nv:%d.%m.%Y %H:%M}, «ожидает»; комментарий: {comment}", args))
    visit_checkout_steps(plan,'purchase')
    return plan


def advance_plan(plan,r,today):
    if r.main_services or r.deposit_used or r.payments or r.promo or not r.pledge_method or r.total!=r.pledge:
        plan.questions.append('Для предоплаты будущего абонемента нужны точная сумма, способ оплаты и совпадающее «Итого», отдельно от сеанса старого абонемента.')
        return plan
    base=r.model_dump()
    base.update(pledge=0,pledge_method=None,total=None,prepayment_left=None)
    normal=build_plan(base,today,plan.location_id,skip_next=plan.skip_next_reason=='unlinked_client',self_booking=plan.client_self_booking)
    if normal.questions:return normal
    normal.membership_advance={'amount':r.pledge,'payments':[{'method':r.pledge_method,'amount':r.pledge}]}
    visit_checkout_steps(normal,'advance')
    return normal


def visit_checkout_steps(plan,mode):
    """All new money is received on the current visit card."""
    ending=[step for step in plan.steps if step.kind in ('mark_attended','create_next')]
    spec=plan.membership_purchase if mode=='purchase' else plan.membership_advance if mode in ('advance','service_advance') else plan.membership_topup
    steps=[Step('add_visit_membership' if mode=='purchase' else 'add_visit_topup_certificates',
                'Добавить абонемент в карточку текущего визита' if mode=='purchase' else 'Оформить предоплату будущего абонемента сертификатом в карточке визита' if mode=='advance' else 'Оформить сертификаты доплаты в карточке текущего визита'),
           Step('redeem_visit_membership','Списать один сеанс с выбранного абонемента')]
    if mode=='service_advance':
        steps=steps[:1]
        steps[0].text='Добавить сертификат предоплаты в карточку текущего визита'
        if spec.get('deposit'):
            # The prepayment taken earlier is subtracted from the service before today's money.
            steps.append(Step('pay_visit_deposit',f'Списать прежнюю предоплату {money(spec["deposit"])} в оплату услуги',{'amount':spec['deposit']}))
    if mode=='purchase':
        steps.append(Step('pay_visit_certificate','Зачесть проверенный сертификат в покупку внутри визита'))
    for payment in spec['payments']:
        steps.append(Step('pay_visit_account',f'Оплата в текущем визите: {"наличные" if payment["method"]=="cash" else "перевод"} {money(payment["amount"])}',payment))
    if mode=='topup':
        steps.append(Step('apply_visit_topup_certificates','Погасить долг выбранного абонемента оплаченными сертификатами этого визита'))
    plan.steps=steps+ending


def service_advance_plan(plan,r,today):
    if r.certificate_used or not r.main_services or not (r.payments or r.deposit_used):
        plan.questions.append('Оплата услуги с новой предоплатой требует отдельных сумм услуги и сертификата без списания прежнего депозита.')
        return plan
    if not r.promo and not r.next_service and plan.skip_next_reason!='unlinked_client':
        plan.questions.append('Какой комплекс ЛЭ поставить в следующую запись? Например, «1/3» — «ЛЭ Комплекс 1».')
        return plan
    method=r.pledge_method
    if method is None and len({p.method for p in r.payments})==1:method=r.payments[0].method
    paid=sum(p.amount for p in r.payments)
    # «Итого» may cover everything received or only the service itself (deposit + payment); both are consistent.
    if method is None or r.total not in (paid+r.pledge,(r.deposit_used or 0)+paid):
        plan.questions.append('Укажите способ предоплаты и точный итог: оплата услуги плюс сумма нового сертификата.')
        return plan
    base=r.model_dump();base.update(pledge=0,pledge_method=None,total=paid,prepayment_left=None)
    normal=build_plan(base,today,plan.location_id,skip_next=plan.skip_next_reason=='unlinked_client',self_booking=plan.client_self_booking)
    if normal.questions:return normal
    nxt=next((s for s in normal.steps if s.kind=='create_next'),None)
    if nxt and meaningful_prepayment(r.pledge):
        nxt.args['comment_template']=(nxt.args['comment_template']+f' пред {r.pledge}').strip()
        nxt.text=nxt.text.split('; комментарий:')[0]+'; комментарий: '+nxt.args['comment_template']
    receipts={}
    for p in r.payments:receipts[p.method]=receipts.get(p.method,0)+p.amount
    receipts[method]=receipts.get(method,0)+r.pledge
    normal.membership_advance={'amount':r.pledge,'service_payment':paid,'deposit':r.deposit_used or 0,
        'service_payments':[p.model_dump() for p in r.payments],
        'payments':[{'method':m,'amount':v} for m,v in receipts.items()]}
    if r.promo and r.pledge>=PROMO_MIN_PLEDGE:
        from visit_addons import ADDONS
        core=[x for x in r.main_services if not any(p.search(x.name or '') for p in ADDONS.values())]
        if len(core)!=1 or not core[0].price:
            plan.questions.append('Уточните одну акционную услугу и её ненулевую цену.')
            return plan
        normal.membership_advance['promo_price']=core[0].price
    visit_checkout_steps(normal,'service_advance')
    return normal
