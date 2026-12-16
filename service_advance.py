"""An ordinary paid service and a certificate for a future membership, on one visit."""
import copy

from closing_policy import meaningful_prepayment
from loyalty_data import client_loyalty
from rules import Step
from visit_closing import VisitClosing,fail,integer


async def prepare_service_advance(alt,appt,plan):
    spec=plan.membership_advance
    if not appt.client_id or plan.membership_purchase or plan.membership_topup:
        fail('Оплата услуги с предоплатой требует карточки клиента без покупки или списания абонемента.')
    promo=spec.get('promo_price')
    if promo:
        from visit_promo import rewritten
        if rewritten(appt.services,promo)!='done':
            fail('Сначала акцию нужно обнулить и добавить «+ предоплата от 100000 сум или покупка абонемента» по цене акции.')
    amount=integer(spec.get('amount'),positive=True)
    service=integer(spec.get('service_payment') or 0)
    if not service and not spec.get('deposit') and not plan.approved_gift_service:fail('Не указана оплата услуги.')
    if sum(p['amount'] for p in spec['payments'])!=service+amount or sum(p['amount'] for p in spec['service_payments'])!=service:
        fail('Оплата услуги и предоплата не совпали с общей полученной суммой.')
    legacy=copy.deepcopy(plan);legacy.membership_advance=None;legacy.reported_prepayment=None;legacy.reported_debt=None
    deposit=integer(spec.get('deposit') or 0)
    legacy.steps=([Step('pay_deposit','Прежняя предоплата',{'amount':deposit})] if deposit else [])+[Step('pay_account','Оплата услуги',p) for p in spec['service_payments']]+[s for s in legacy.steps if s.kind in ('mark_attended','create_next')]
    prepared=await VisitClosing.prepare_execution(alt,appt,legacy,preview=True)
    if prepared.quote['due']!=service+deposit:fail('Стоимость услуги в Altegio отличается от отчёта.')
    deposit_payment=None
    if deposit:
        found=[p for p in prepared.quote['payments'] if p['kind']=='pay_deposit']
        if len(found)!=1 or found[0]['amount']!=deposit:fail('Не подтверждена прежняя предоплата клиента.')
        deposit_payment=found[0]
    loyalty=await client_loyalty(alt,appt.client_id)
    offer={'advance':amount,'service_payment':service,'debt':0,'deposit':deposit_payment,
           'existing_certificates':[{'id':c['id'],'balance':c['balance']} for c in loyalty['certificates']],
           'existing_memberships':[{'id':m['id'],'balance':m.get('united_balance',m.get('united_balance_services_count'))} for m in loyalty['abonements']]}
    comment=f'пред {amount}' if meaningful_prepayment(amount) else ''
    step=next((s for s in legacy.steps if s.kind=='create_next'),None)
    if step:
        step.args['comment_template']=comment
        step.text=step.text.split('; комментарий:')[0]+'; комментарий: '+(comment or 'пустой')
    prepared.quote=dict(prepared.quote,service_advance=offer)
    prepared.summary=[f'Услуга {service}; сертификат предоплаты {amount}. Новый абонемент не открывается.',
                      *(['Акция обнулена, её цена перенесена в «+ предоплата от 100000 сум или покупка абонемента».'] if promo else []),*prepared.summary]
    return legacy,prepared,{'offer':offer,'base':alt._closing,'sale':None}


async def prepare_service_purchase(alt,appt,plan):
    """Service (or a zeroed promo with «+ предоплата») paid first, then a new membership opened
    on this visit from 1/3 of its price; the rest is its debt and no session is used today."""
    from closing_policy import PRICE_ROUNDING,debt_suffix
    from membership_purchase import purchase_offer
    spec=plan.membership_advance
    purchase=spec.get('purchase') or {}
    if not appt.client_id or plan.membership_purchase or plan.membership_topup or spec.get('deposit') or not purchase.get('no_session'):
        fail('Открытие абонемента вместе с оплатой услуги требует карточки клиента без других абонементных операций.')
    promo=spec.get('promo_price')
    if promo:
        from visit_promo import rewritten
        if rewritten(appt.services,promo)!='done':
            fail('Сначала акцию нужно обнулить и добавить «+ предоплата от 100000 сум или покупка абонемента» по цене акции.')
    service=integer(spec.get('service_payment'),positive=True)
    amount=integer(spec.get('amount'),positive=True)
    if (sum(p['amount'] for p in spec['service_payments'])!=service or sum(p['amount'] for p in purchase['payments'])!=amount
            or spec['payments']!=spec['service_payments']+purchase['payments']):
        fail('Оплата услуги и оплата абонемента не совпали с общей полученной суммой.')
    legacy=copy.deepcopy(plan);legacy.membership_advance=None;legacy.reported_prepayment=None;legacy.reported_debt=None
    legacy.steps=[Step('pay_account','Оплата услуги',p) for p in spec['service_payments']]+[s for s in legacy.steps if s.kind in ('mark_attended','create_next')]
    prepared=await VisitClosing.prepare_execution(alt,appt,legacy,preview=True)
    if prepared.quote['due']!=service:fail('Стоимость услуги в Altegio отличается от отчёта.')
    loyalty=await client_loyalty(alt,appt.client_id)
    offer,card=await purchase_offer(alt,appt,purchase,loyalty)
    if card is not None or offer['certificate'] is not None:
        fail('Абонемент вместе с услугой открывается только на сегодняшние деньги, без сертификата.')
    reported=purchase.get('reported_debt')
    if reported is not None and abs(offer['debt']-reported)>=PRICE_ROUNDING:
        fail(f'Долг по отчёту {reported}, а по прайсу абонемента {offer["debt"]}. Уточните цену или долг; ничего не изменено.')
    offer=dict(offer,service_payment=service,
               existing_memberships=[{'id':m['id'],'balance':m.get('united_balance',m.get('united_balance_services_count'))} for m in loyalty['abonements']],
               existing_certificates=[{'id':c['id'],'balance':c['balance']} for c in loyalty['certificates']])
    comment=f"ост {offer['total']}/{offer['total']}"+debt_suffix(offer['debt'])
    step=next((s for s in legacy.steps if s.kind=='create_next'),None)
    if step:
        step.args['comment_template']=comment
        step.text=step.text.split('; комментарий:')[0]+'; комментарий: '+comment
    prepared.quote=dict(prepared.quote,service_purchase=offer)
    money=lambda v:f'{v:,}'.replace(',',' ')
    prepared.summary=[f'Услуга {money(service)} оплачивается первой.',
                      *(['Акция обнулена, её цена перенесена в «+ предоплата от 100000 сум или покупка абонемента».'] if promo else []),
                      f"Новый абонемент из прайса Altegio: {offer['title']}, цена {money(offer['price'])}, дата продажи {appt.dt:%d.%m.%Y}.",
                      f"На абонемент сегодня: {money(amount)}. Долг: {money(offer['debt'])}. Сеанс сегодня не списывается: ост {offer['total']}/{offer['total']}.",
                      *prepared.summary]
    return legacy,prepared,{'offer':offer,'base':alt._closing,'sale':None}
