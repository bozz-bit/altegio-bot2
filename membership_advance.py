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
