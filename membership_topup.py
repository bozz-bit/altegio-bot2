"""Pay the selected existing membership sale, then redeem exactly one visit.

Preparation is GET-only. Each payment is journaled by the executor and verified
by new transaction IDs and the selected sale-item debt, never the client balance.
"""
import asyncio
import copy
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from financial_context import financial_context, item_debt, membership_transaction
from loyalty_data import client_loyalty
from membership_purchase import matches_type
from visit_closing import VisitClosing, digest, due, fail, integer, membership_balance, state_fingerprint


def member_stamp(member):
    return digest({k:member.get(k) for k in ('id','goods_transaction_id','type','number','is_frozen',
                  'is_united_balance','is_united_balance_unlimited','united_balance',
                  'united_balance_services_count','expiration_date')})


def transaction_stamp(transaction):
    return digest({k:transaction.get(k) for k in ('id','document_id','company_id','location_id',
                  'client_id','type_id','good_id','cost','amount','master_id','storage_id','date','deleted')})


async def snapshot(alt, appt, membership_id, item_id, document_id):
    loyalty, transaction, sale = await asyncio.gather(
        client_loyalty(alt,appt.client_id),
        alt._request('GET',f'/storage_operations/goods_transactions/{alt.location_id}/{item_id}'),
        alt._sale(document_id))
    selected=[m for m in loyalty['abonements'] if m['id']==membership_id]
    if len(selected)!=1 or selected[0].get('goods_transaction_id')!=item_id:
        fail('Выбранный абонемент больше не связан с проверенной покупкой клиента.')
    tx=transaction['data']
    if (tx.get('id'),tx.get('document_id'),tx.get('company_id',tx.get('location_id')),tx.get('client_id'),tx.get('type_id')) != (item_id,document_id,alt.location_id,appt.client_id,1) or tx.get('deleted'):
        fail('Не подтверждена принадлежность покупки абонемента клиенту и филиалу.')
    if isinstance(tx.get('amount'),bool) or tx.get('amount') not in (1,-1):
        fail('Покупка должна содержать одну единицу выбранного абонемента.')
    items=[i for i in sale['state']['items'] if i['id']==item_id]
    if len(items)!=1 or items[0].get('good_id')!=tx.get('good_id') or integer(items[0].get('amount'),positive=True)!=1 or items[0].get('service_id'):
        fail('Не подтверждена единственная товарная позиция выбранного абонемента.')
    debt,_=item_debt(sale,item_id)
    # The API accepts a document payment, not an explicit item allocation.
    # Every other item must already be settled, otherwise automatic allocation is ambiguous.
    if debt!=due(sale):
        fail('В документе есть долг по другим позициям. Доплату нельзя однозначно отнести к выбранному абонементу.')
    return selected[0],tx,sale,debt


async def prepare_topup(alt, appt, plan, *, preview, via_visit=False):
    alt._topup=None
    spec=plan.membership_topup
    if not appt.client_id or plan.skip_next_reason not in (None,'location_policy','client_self_booking','no_next_date') or plan.membership_purchase:
        fail('Для доплаты нужна привязанная карточка и существующий абонемент.')
    expected=['pay_membership_topup_account']*len(spec['payments'])+['pay_membership','mark_attended']+([] if plan.skip_next_reason else ['create_next'])
    if [s.kind for s in plan.steps]!=expected or [s.args for s in plan.steps[:len(spec['payments'])]]!=spec['payments']:
        fail('Нарушен порядок оплаты существующего абонемента и списания сеанса.')
    addons=spec.get('addons') or []
    checked_plan=copy.deepcopy(plan)
    core=None;addon_items=[];addon_amount=0
    if addons:
        from visit_addons import addon_title, MAX_ADDON_PRICE
        if not via_visit:fail('Дополнительные услуги оплачиваются только в текущем визите.')
        fresh=await alt.get_appointment(appt.id)
        expected=sorted((a['name'],integer(a['price'],positive=True)) for a in addons)
        actual=sorted((addon_title(s['name']),s['price']) for s in fresh.services if addon_title(s['name']))
        cores=[s for s in fresh.services if not addon_title(s['name'])]
        if (actual!=expected or len(cores)!=1 or len(set(n for n,p in expected))!=len(expected)
                or any(not n or p>MAX_ADDON_PRICE for n,p in expected)):
            fail('Состав или цены дополнительных услуг отличаются от отчёта.')
        core=cores[0]
        if not checked_plan.selected_next_service_ids:
            nxt=next((s for s in checked_plan.steps if s.kind=='create_next'),None)
            if nxt and not nxt.args['service']:checked_plan.selected_next_service_ids=[core['id']]
        checked_plan.reported_services=[]
        addon_amount=sum(p for n,p in expected)
    prepared=await VisitClosing.prepare_execution(alt,appt,checked_plan,preview=True,_purchase_checks_only=True)
    base=copy.deepcopy(alt._closing)
    core_amount=base['prepared'].quote['due']-addon_amount
    if core:
        matched=[i for i in base['sale']['state']['items'] if i.get('service_id')==core['id']]
        addon_items=[i['id'] for i in base['sale']['state']['items'] if i.get('service_id')!=core['id']]
        if len(matched)!=1 or integer(matched[0].get('cost_to_pay_total'))!=core_amount or core_amount<=0:
            fail('Не подтверждена отдельная услуга, покрываемая абонементом.')
        core=matched[0]

    options=[p for p in base['sale']['payment_methods'] if p.get('slug')=='loyalty_abonement'
             and p.get('is_applicable') is True and p.get('applicable_count')==1
             and (integer(p.get('applicable_amount'))==core_amount if addons else integer(p.get('applicable_amount'))>=core_amount)]
    if plan.selected_membership_id is not None:
        options=[p for p in options if p.get('loyalty_abonement_id')==plan.selected_membership_id]
    if spec['title']:
        options=[p for p in options if matches_type((p.get('loyalty_abonement') or {}).get('type',{}),spec['title'],spec['total'])]
    elif spec['total'] is not None:
        options=[p for p in options if membership_balance(p.get('loyalty_abonement',{}))[1]==spec['total']]
    if len(options)!=1:
        fail('Не найден единственный существующий абонемент, покрывающий этот визит. Уточните тип/число сеансов; новый абонемент автоматически не создаётся.')
    option=options[0]
    mid=integer(option.get('loyalty_abonement_id'),positive=True)
    before,total=membership_balance(option['loyalty_abonement'],effective_total=getattr(alt,'_membership_bonus_totals',{}).get(mid))
    if not before:
        fail('В существующем абонементе не осталось сеансов.')
    details=option['loyalty_abonement']
    expiry=details.get('expiration_date')
    if expiry and datetime.fromisoformat(expiry).replace(tzinfo=None)<=datetime.now(ZoneInfo(os.getenv('BUSINESS_TIMEZONE','Asia/Qyzylorda'))).replace(tzinfo=None):
        fail('Срок выбранного абонемента истёк. Доплата автоматически не проводится.')
    if details.get('type',{}).get('is_code_required') and not str(details.get('number') or '').strip():
        fail('Не получен код абонемента для последующего списания сеанса.')
    loyalty=await client_loyalty(alt,appt.client_id)
    members=[m for m in loyalty['abonements'] if m['id']==mid]
    if len(members)!=1 or not members[0].get('goods_transaction_id'):
        fail('Не найдена покупка выбранного абонемента в карточке клиента.')
    item=integer(members[0]['goods_transaction_id'],positive=True)
    transaction=await membership_transaction(alt,item)
    document=integer(transaction.get('document_id'),positive=True)
    if document==base['document']:
        fail('Покупка абонемента и текущая услуга находятся в одном документе. Нужна отдельная проверка распределения оплат.')
    member,tx,sale,debt=await snapshot(alt,appt,mid,item,document)
    if integer(member.get('united_balance',member.get('united_balance_services_count')))!=before:
        fail('Остаток сеансов в лояльности не совпал с доступным способом оплаты визита.')
    paid=sum(integer(p['amount'],positive=True) for p in spec['payments'])-addon_amount
    if paid<=0:fail('После оплаты дополнительных услуг не осталось доплаты по абонементу.')
    excess=max(0,paid-debt)
    after=max(0,debt-paid)
    errors=[]
    if excess and not via_visit:
        errors.append('Переплата проводится только сертификатами в карточке текущего визита.')
    nominal=option['loyalty_abonement']['type']['united_balance_services_count']
    if spec['session'] is not None and spec['session']!=total-before+1 and not (total>nominal and plan.membership_session_is_clinic):
        errors.append(f'В отчёте сеанс №{spec["session"]}, а по остатку Altegio следующим будет №{total-before+1}.')
    if spec['price'] is not None and (integer(tx.get('cost'))!=spec['price'] or next(i for i in sale['state']['items'] if i['id']==item)['cost_to_pay_total']!=spec['price']):
        errors.append('Полная цена из отчёта отличается от исторической покупки выбранного абонемента.')
    if errors:
        fail('\n'.join(errors)+'\nУточните данные; деньги и визит не изменены.')
    payments=[]
    for requested in spec['payments']:
        cash=requested['method']=='cash'
        if via_visit:
            payments.append({'cash':cash,'amount':requested['amount']})
            continue
        choices=[p for p in sale['payment_methods'] if p.get('slug')=='account' and p.get('is_applicable') is True
                 and (p.get('account') or {}).get('is_cash') is cash]
        if len(choices)!=1:
            fail('Не найдена единственная касса для доплаты наличными или переводом.')
        option=choices[0]
        cap=integer(option.get('applicable_amount'))
        if cap<requested['amount'] or (option.get('is_partial_allowed') is False and cap!=requested['amount']):
            fail('Касса не разрешает указанную частичную доплату.')
        payments.append({'method':{'slug':'account','account_id':integer(option.get('account_id'),positive=True)},
                         'cash':cash,'amount':requested['amount']})
    finance=await financial_context(alt,await alt._raw_record(appt.id),mid,debt,
                                    None if excess else plan.reported_prepayment,read_prepayment=bool(excess))
    prepayment_after=(finance['prepayment'] or 0)+excess
    from closing_policy import meaningful_prepayment
    display_after=(finance.get('display_prepayment') or 0)+(meaningful_prepayment(excess) or 0)
    if excess and plan.reported_prepayment is not None and plan.reported_prepayment!=display_after:
        fail(f'После погашения долга учитываемая предоплата составит {display_after}, а в отчёте предоплата {plan.reported_prepayment}. Деньги не проведены.')
    if finance['purchase_document']!=document or finance['purchase_item']!=item or finance['debt']!=debt:
        fail('Покупка изменилась во время проверки доплаты.')
    offer={'membership':mid,'title':(member.get('type') or {}).get('title'),
           'before':before,'total':total,'document':document,'item':item,
           'debt_before':debt,'debt':after,'payments':payments,'state':state_fingerprint(sale),
           'member':member_stamp(member),'transaction':transaction_stamp(tx),'financial_before':finance}
    if addons:offer.update(addon_amount=addon_amount,addon_items=addon_items,core_item=core['id'],core_amount=core_amount,topup_amount=paid)
    if excess:offer.update(excess=excess,prepayment_after=prepayment_after)
    quote=dict(prepared.quote,version=4,topup=offer)
    if not preview and quote!=plan.execution_quote:
        fail('Перед доплатой изменились долг, абонемент, касса, текущий визит или следующее окно. Деньги не проведены.')
    from closing_policy import debt_suffix
    comment='ост {balance}'+debt_suffix(after)
    prepayment=plan.reported_prepayment
    if prepayment:
        comment+=f' пред {prepayment}'
    next_step=next((s for s in plan.steps if s.kind=='create_next'),None)
    if next_step and preview:
        next_step.args['comment_template']=comment
        next_step.text=next_step.text.split('; комментарий:')[0]+'; комментарий: '+comment
    elif next_step and next_step.args['comment_template']!=comment:
        fail('Комментарий следующей записи не совпадает с проверенным долгом после доплаты.')
    prepared.quote=quote
    prepared.summary=[f'Доплата к существующему абонементу: {offer["title"]}.',
                      f'Долг до оплаты {debt}; доплата {paid}; долг после оплаты {after}.',
                      f'После сеанса: ост {before-1}/{total}.',*prepared.summary]
    if excess:prepared.summary.append(f'Переплата {excess} останется на сертификатах; их остаток после визита {prepayment_after}.')
    alt._topup={'plan':plan,'appt':appt,'base':base,'prepared':prepared,'offer':offer,'sale':sale,'paid':0}
    return prepared


def context(alt,appt):
    ctx=getattr(alt,'_topup',None)
    if not ctx or (ctx['appt'].id,ctx['appt'].client_id,ctx['appt'].location_id)!=(appt.id,appt.client_id,alt.location_id):
        fail('Не подготовлена доплата для этого визита и клиента.')
    return ctx


async def pay(alt,appt,args):
    ctx=context(alt,appt)
    offer=ctx['offer']
    index=ctx['paid']
    if index>=len(offer['payments']) or args!=ctx['plan'].membership_topup['payments'][index]:
        fail('Доплата не совпадает с подготовленным отчётом или уже выполнена.')
    payment=offer['payments'][index]
    alt._closing=ctx['base']
    await alt._unchanged(allowed_attendance=(2,))
    member,tx,before,debt=await snapshot(alt,appt,offer['membership'],offer['item'],offer['document'])
    if state_fingerprint(before)!=state_fingerprint(ctx['sale']) or member_stamp(member)!=offer['member'] or transaction_stamp(tx)!=offer['transaction']:
        fail('Покупка или остаток абонемента изменились перед доплатой.')
    methods=[p for p in before['payment_methods'] if p.get('slug')=='account' and p.get('account_id')==payment['method']['account_id'] and p.get('is_applicable') is True]
    if len(methods)!=1 or (methods[0].get('account') or {}).get('is_cash') is not payment['cash'] or integer(methods[0].get('applicable_amount'))<payment['amount'] or (methods[0].get('is_partial_allowed') is False and integer(methods[0].get('applicable_amount'))!=payment['amount']):
        fail('Перед доплатой изменилась касса или допустимая сумма оплаты.')
    await alt._request('POST',f'/locations/{alt.location_id}/sale/{offer["document"]}/payment',
                       json={'payment':{'method':payment['method'],'amount':payment['amount']}})
    after=await alt._sale(offer['document'])
    old={r['id']:r for r in before['state']['payment_transactions']}
    new={r['id']:r for r in after['state']['payment_transactions']}
    added=[r for identity,r in new.items() if identity not in old]
    alt.last_result={'document':offer['document'],'membership':offer['membership'],'item':offer['item'],
                     'transaction_ids':[r['id'] for r in added]}
    if not added or any(new.get(identity)!=row for identity,row in old.items()) or before['state']['items']!=after['state']['items'] or before['state']['loyalty_transactions']!=after['state']['loyalty_transactions']:
        fail('Не подтверждена отдельная доплата. Повтор запрещён.')
    single=len(before['state']['items'])==1
    if any(r.get('account_id')!=payment['method']['account_id'] or r.get('document_id')!=offer['document'] or
           (r.get('sale_item_id')!=offer['item'] and not (single and r.get('sale_item_id') in (None,0))) for r in added) or sum(integer(r.get('amount'),positive=True) for r in added)!=payment['amount']:
        fail('Источник, сумма или позиция доплаты не подтверждены. Повтор запрещён.')
    remaining,_=item_debt(after,offer['item'])
    if remaining!=debt-payment['amount'] or due(after)!=due(before)-payment['amount']:
        fail('Долг не уменьшился на точную сумму доплаты. Повтор запрещён.')
    member,tx,verified,verified_debt=await snapshot(alt,appt,offer['membership'],offer['item'],offer['document'])
    if member_stamp(member)!=offer['member'] or transaction_stamp(tx)!=offer['transaction'] or state_fingerprint(verified)!=state_fingerprint(after) or verified_debt!=remaining:
        fail('После доплаты изменился абонемент или покупка. Автоматический повтор запрещён.')
    ctx['sale'],ctx['paid']=after,index+1


async def prepare_redemption(alt,appt):
    ctx=context(alt,appt)
    offer=ctx['offer']
    if ctx['paid']!=len(offer['payments']):
        fail('Доплата по абонементу ещё не завершена.')
    _,_,sale,debt=await snapshot(alt,appt,offer['membership'],offer['item'],offer['document'])
    if debt!=offer['debt'] or state_fingerprint(sale)!=state_fingerprint(ctx['sale']):
        fail('После доплаты долг не совпал с проверенным отчётом.')
    redemption=copy.deepcopy(ctx['plan'])
    redemption.membership_topup=None
    redemption.reported_debt=offer['debt']
    redemption.selected_membership_id=offer['membership']
    redemption.execution_quote=None
    redemption.steps=[s for s in redemption.steps if s.kind!='pay_membership_topup_account']
    redemption.steps[-1].args.pop('auto_time',None)
    prepared=await VisitClosing.prepare_execution(alt,appt,redemption,preview=True)
    frozen=ctx['prepared'].quote
    if any(prepared.quote.get(k)!=frozen.get(k) for k in ('location','appointment','document','source','state','due','next')):
        fail('После доплаты изменился текущий визит или следующее окно. Сеанс не списан.')
    payments=prepared.quote['payments']
    if len(payments)!=1 or payments[0]['method'].get('loyalty_abonement_id')!=offer['membership'] or (payments[0]['before'],payments[0]['total'])!=(offer['before'],offer['total']):
        fail('Не подтверждено списание ровно одного сеанса с оплаченного абонемента.')
    return prepared
