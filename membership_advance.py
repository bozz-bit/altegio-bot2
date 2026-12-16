"""Last old session plus a paid certificate for a future membership."""
import copy

from closing_policy import COMMENT_MINIMUM,meaningful_prepayment
from loyalty_data import client_loyalty
from membership_topup import snapshot
from rules import Step
from visit_closing import VisitClosing,fail,integer,state_fingerprint


async def prepare_advance(alt,appt,plan):
    if plan.membership_purchase or plan.membership_topup or not appt.client_id:
        fail('Предоплата будущего абонемента требует карточки клиента и отдельного старого абонемента.')
    legacy=copy.deepcopy(plan)
    legacy.membership_advance=None
    legacy.reported_prepayment=None
    legacy.steps=[Step('pay_membership','Списать последний сеанс старого абонемента'),
                  *[s for s in legacy.steps if s.kind in ('mark_attended','create_next')]]
    prepared=await VisitClosing.prepare_execution(alt,appt,legacy,preview=True)
    base=alt._closing
    methods=[p for p in prepared.quote['payments'] if p['kind']=='pay_membership']
    if len(methods)!=1 or len(prepared.quote['payments'])!=1 or methods[0]['before']!=1:
        fail('Для этой операции должен оставаться ровно один сеанс старого абонемента.')
    selected=methods[0];mid=selected['method']['loyalty_abonement_id']
    loyalty=await client_loyalty(alt,appt.client_id)
    if any(meaningful_prepayment(integer(c.get('balance'))) for c in loyalty['certificates']):
        fail('У клиента уже есть значимая предоплата. Перед новым сертификатом нужно сверить её назначение.')
    members=[m for m in loyalty['abonements'] if m['id']==mid]
    if len(members)!=1 or not members[0].get('goods_transaction_id'):
        fail('Не найдена проверенная покупка старого абонемента.')
    item=members[0]['goods_transaction_id']
    tx=(await alt._request('GET',f'/storage_operations/goods_transactions/{alt.location_id}/{item}'))['data']
    document=integer(tx.get('document_id'),positive=True)
    _,_,sale,debt=await snapshot(alt,appt,mid,item,document)
    if debt>=COMMENT_MINIMUM:
        fail('У старого абонемента есть долг. Предоплату будущего абонемента нельзя автоматически направлять на него.')
    amount=integer(plan.membership_advance['amount'],positive=True)
    if sum(p['amount'] for p in plan.membership_advance['payments'])!=amount:
        fail('Сумма поступлений не совпала с суммой сертификата.')
    comment=f'пред {amount}' if meaningful_prepayment(amount) else ''
    next_step=next((s for s in legacy.steps if s.kind=='create_next'),None)
    if next_step:
        next_step.args['comment_template']=comment
        next_step.text=next_step.text.split('; комментарий:')[0]+'; комментарий: '+(comment or 'пустой')
    offer={'membership':mid,'before':1,'total':selected['total'],'document':document,'item':item,
           'debt':debt,'advance':amount,'state':state_fingerprint(sale),
           'existing_certificates':[{'id':c['id'],'balance':c['balance']} for c in loyalty['certificates']]}
    prepared.quote=dict(prepared.quote,advance=offer)
    prepared.summary=[f'Последний сеанс старого абонемента; {amount} — новый сертификат для будущей покупки. Новый абонемент не открывается.',*prepared.summary]
    return legacy,prepared,{'offer':offer,'base':base,'sale':sale}


async def prepare_advance_purchase(alt,appt,plan):
    """Last old session used in the visit, then a new membership opened from 1/3 of its price."""
    from closing_policy import PRICE_ROUNDING,debt_suffix
    from membership_purchase import purchase_offer
    spec=plan.membership_advance
    purchase=spec.get('purchase') or {}
    if plan.membership_purchase or plan.membership_topup or not appt.client_id or not spec.get('old_session') or not purchase.get('no_session'):
        fail('Открытие нового абонемента после сеанса старого требует карточки клиента без других абонементных операций.')
    amount=integer(spec['amount'],positive=True)
    if spec['payments']!=purchase['payments'] or sum(p['amount'] for p in spec['payments'])!=amount:
        fail('Сумма поступлений не совпала с оплатой нового абонемента.')
    legacy=copy.deepcopy(plan)
    legacy.membership_advance=None
    legacy.reported_prepayment=legacy.reported_debt=None
    legacy.steps=[Step('pay_membership','Списать сеанс старого абонемента'),
                  *[s for s in legacy.steps if s.kind in ('mark_attended','create_next')]]
    prepared=await VisitClosing.prepare_execution(alt,appt,legacy,preview=True)
    base=alt._closing
    methods=[p for p in prepared.quote['payments'] if p['kind']=='pay_membership']
    if len(methods)!=1 or len(prepared.quote['payments'])!=1:
        fail('Не подтверждено единственное списание сеанса старого абонемента.')
    selected=methods[0];mid=selected['method']['loyalty_abonement_id']
    if selected['before']!=1:
        fail(f"У старого абонемента после сегодняшнего сеанса останется {selected['before']-1}. Новый абонемент автоматически открываю только вместе с последним сеансом старого.")
    loyalty=await client_loyalty(alt,appt.client_id)
    members=[m for m in loyalty['abonements'] if m['id']==mid]
    if len(members)!=1 or not members[0].get('goods_transaction_id'):
        fail('Не найдена проверенная покупка старого абонемента.')
    item=members[0]['goods_transaction_id']
    tx=(await alt._request('GET',f'/storage_operations/goods_transactions/{alt.location_id}/{item}'))['data']
    document=integer(tx.get('document_id'),positive=True)
    _,_,sale,old_debt=await snapshot(alt,appt,mid,item,document)
    if old_debt>=COMMENT_MINIMUM:
        fail(f'У старого абонемента долг {old_debt}. Деньги за новый абонемент автоматически не распределяю — уточните, что гасится.')
    new,card=await purchase_offer(alt,appt,dict(purchase,replaces=mid),loyalty)
    if card is not None or new['certificate'] is not None:
        fail('Новый абонемент здесь открывается только на сегодняшние деньги, без сертификата.')
    reported=purchase.get('reported_debt')
    if reported is not None and abs(new['debt']-reported)>=PRICE_ROUNDING:
        fail(f'Долг по отчёту {reported}, а по прайсу нового абонемента {new["debt"]}. Уточните цену или долг; ничего не изменено.')
    comment=f"ост {new['total']}/{new['total']}"+debt_suffix(new['debt'])
    next_step=next((s for s in legacy.steps if s.kind=='create_next'),None)
    if next_step:
        next_step.args['comment_template']=comment
        next_step.text=next_step.text.split('; комментарий:')[0]+'; комментарий: '+comment
    offer={'membership':mid,'before':1,'total':selected['total'],'document':document,'item':item,'old_debt':old_debt,
           'state':state_fingerprint(sale),'new':new,'debt':new['debt'],
           'existing_memberships':[{'id':m['id'],'balance':m.get('united_balance',m.get('united_balance_services_count'))} for m in loyalty['abonements'] if m['id']!=mid],
           'existing_certificates':[{'id':c['id'],'balance':c['balance']} for c in loyalty['certificates']]}
    prepared.quote=dict(prepared.quote,advance_purchase=offer)
    money=lambda v:f'{v:,}'.replace(',',' ')
    prepared.summary=[f"Последний сеанс старого абонемента: ост 0/{selected['total']}.",
                      f"Новый абонемент из прайса Altegio: {new['title']}, цена {money(new['price'])}, дата продажи {appt.dt:%d.%m.%Y}.",
                      f"На новый абонемент сегодня: {money(amount)}. Долг: {money(new['debt'])}. Его сеансы — со следующего визита: ост {new['total']}/{new['total']}.",
                      *prepared.summary]
    return legacy,prepared,{'offer':offer,'base':base,'sale':sale}
