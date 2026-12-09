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
    if not service and not spec.get('deposit'):fail('Не указана оплата услуги.')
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
