"""Loyalty sales and all received money belong to the current visit card.

New memberships are visit products. For an old membership a paid gift card is
issued on this visit and immediately redeemed against that membership's debt;
the cash receipt is recorded once, on the current visit, never on the old sale.
"""
import asyncio
import copy
from datetime import datetime

from altegio import AltegioError
from financial_context import financial_context, item_debt
from loyalty_data import client_loyalty
from membership_purchase import certificate_valid, products_catalog
from rules import Step,visit_checkout_steps
from visit_closing import digest, due, fail, integer, membership_balance, state_fingerprint, verify_membership_redemption
from visit_goods import append, product_line, read


async def bridge_products(alt, amount, staff):
    kinds=[]
    for page in range(1,101):
        rows=(await alt._request('GET',f'/locations/{alt.location_id}/loyalty/gift_card_types/search',params={'page':page,'page_size':100}))['data']
        if not isinstance(rows,list):
            fail('Не получен полный каталог сертификатов для доплаты в текущем визите.')
        kinds.extend(rows)
        if len(rows)<100:break
    else:fail('Каталог сертификатов загружен не полностью.')
    products,storages=await asyncio.gather(products_catalog(alt),alt._request('GET',f'/storages/{alt.location_id}'))
    warehouses=[r for r in storages['data'] if r.get('for_sale')==1]
    if len(warehouses)!=1:
        fail('Не найден единственный склад продажи сертификатов в карточке визита.')
    offers={}
    for kind in kinds:
        face=integer(kind.get('balance'))
        if face<=0 or face>amount or kind.get('item_type_id') not in (0,2,4) or kind.get('is_multi') is not True or kind.get('expiration_type_id')!=0:
            continue
        matches=[p for p in products if p.get('loyalty_certificate_type_id')==kind['id'] and not p.get('deleted') and not p.get('is_archived') and integer(p.get('cost'))==face]
        if len(matches)!=1:continue
        p=matches[0]
        offers.setdefault(face,[]).append({'type':kind['id'],'product':integer(p.get('good_id'),positive=True),
            'unit':integer(p.get('unit_id'),positive=True),'storage':warehouses[0]['id'],'staff':staff,'amount':face})
    # At most one of each existing denomination: no repeated codes or invented nominal.
    coins=[rows[0] for _,rows in sorted(offers.items(),reverse=True) if len(rows)==1]
    combinations={0:[]}
    for coin in coins:
        for subtotal,chosen in list(combinations.items()):
            total=subtotal+coin['amount']
            if total<=amount and len(chosen)<12 and (total not in combinations or len(combinations[total])>len(chosen)+1):
                combinations[total]=chosen+[coin]
        if len(combinations)>100000:
            fail('Не удалось подобрать точные сертификаты без изменения номиналов.')
    if amount not in combinations:
        fail('Для доплаты в текущем визите не найдены сертификаты с точной общей суммой. Деньги не проведены.')
    return combinations[amount]


async def prepayment_master(alt, offer, fallback):
    """Owner 13–15.12.2026: a membership paid with a prepayment certificate is sold on the
    master who took that prepayment (the certificate sale's master). If that master is not
    in this branch's current staff list, or the prepayment was taken in another branch,
    the membership goes to this branch's «Лист ожидания»."""
    tid=(offer.get('certificate') or {}).get('goods_transaction')
    if not tid:return fallback
    staff=(await alt._request('GET',f'/staff/{alt.location_id}'))['data']
    try:
        tx=(await alt._request('GET',f'/storage_operations/goods_transactions/{alt.location_id}/{integer(tid,positive=True)}'))['data']
    except AltegioError as exc:
        if 'не разрешил доступ' not in str(exc):raise
        tx=None  # Altegio refuses a sale of another branch: the prepayment was taken there.
    master=(tx or {}).get('master_id')
    if tx and tx.get('id')==integer(tid) and not tx.get('deleted') and isinstance(master,int) and \
            master in {s.get('id') for s in staff if not s.get('fired') and not s.get('is_deleted')}:
        return master
    waiting=[s['id'] for s in staff if 'ожидан' in str(s.get('name') or '').casefold() and not s.get('fired')]
    if len(waiting)!=1:
        fail('Предоплату брал мастер другого филиала или уволенный мастер, а «Лист ожидания» в филиале не найден однозначно.')
    return waiting[0]


async def prepare(alt,appt,plan,*,preview):
    alt._visit_checkout=None
    mode=('advance_purchase' if plan.membership_advance.get('old_session') else 'service_purchase' if plan.membership_advance.get('purchase') else 'service_advance' if plan.membership_advance.get('service_payment') is not None else 'advance') if plan.membership_advance else 'purchase' if plan.membership_purchase else 'topup'
    legacy=copy.deepcopy(plan)
    if mode=='purchase':
        from membership_purchase import prepare_purchase
        # Read-only reuse: the legacy writer is never used by this flow.
        prepared=await prepare_purchase(alt,appt,legacy,preview=True)
        previous=alt._purchase
        offer=previous['offer']
        products=[{'type':offer['type'],'product':offer['product'],'unit':offer['unit'],'storage':offer['storage'],
                   'staff':await prepayment_master(alt,offer,appt.team_member_id),'amount':offer['price']}]
        base=previous['base']
    elif mode=='advance_purchase':
        from membership_advance import prepare_advance_purchase
        legacy,prepared,previous=await prepare_advance_purchase(alt,appt,plan)
        offer,base=previous['offer'],previous['base']
        new=offer['new']
        products=[{'type':new['type'],'product':new['product'],'unit':new['unit'],'storage':new['storage'],
                   'staff':appt.team_member_id,'amount':new['price']}]
    elif mode=='service_purchase':
        from service_advance import prepare_service_purchase
        legacy,prepared,previous=await prepare_service_purchase(alt,appt,plan)
        offer,base=previous['offer'],previous['base']
        # No prepayment certificate here: the membership is sold on the visit's master.
        products=[{'type':offer['type'],'product':offer['product'],'unit':offer['unit'],'storage':offer['storage'],
                   'staff':appt.team_member_id,'amount':offer['price']}]
    elif mode=='service_advance':
        from service_advance import prepare_service_advance
        legacy,prepared,previous=await prepare_service_advance(alt,appt,plan)
        offer,base=previous['offer'],previous['base']
        products=await bridge_products(alt,offer['advance'],appt.team_member_id)
    elif mode=='advance':
        from membership_advance import prepare_advance
        legacy,prepared,previous=await prepare_advance(alt,appt,plan)
        offer,base=previous['offer'],previous['base']
        products=await bridge_products(alt,offer['advance'],appt.team_member_id)
    else:
        from membership_topup import prepare_topup
        ending=[s for s in plan.steps if s.kind in ('mark_attended','create_next')]
        legacy.steps=[Step('pay_membership_topup_account','',p) for p in plan.membership_topup['payments']]+[Step('pay_membership',''),*ending]
        prepared=await prepare_topup(alt,appt,legacy,preview=True,via_visit=True)
        previous=alt._topup
        offer=previous['offer']
        products=await bridge_products(alt,offer.get('topup_amount',sum(p['amount'] for p in offer['payments'])),appt.team_member_id)
        base=previous['base']
    record=await read(alt,appt)
    # Receipts are selected from this visit, not from the older membership document.
    account_payments=[]
    spec=plan.membership_purchase if mode=='purchase' else plan.membership_advance if mode in ('advance','service_advance','service_purchase','advance_purchase') else plan.membership_topup
    for payment in spec['payments']:
        cash=payment['method']=='cash'
        options=[p for p in base['sale']['payment_methods'] if p.get('slug')=='account' and p.get('is_applicable') is True and (p.get('account') or {}).get('is_cash') is cash]
        if len(options)!=1:fail('В карточке текущего визита не найдена единственная касса для оплаты.')
        account_payments.append({'method':{'slug':'account','account_id':integer(options[0].get('account_id'),positive=True)},'cash':cash,'amount':payment['amount']})
    quote=dict(prepared.quote,version=8,visit_checkout={'mode':mode,'record':digest(record),'products':products,'payments':account_payments})
    if not preview and quote!=plan.execution_quote:
        fail('Перед оплатой изменилась карточка визита, покупка, сертификат или касса. Ничего не проведено.')
    if preview:
        # Legacy preflight has computed the exact final comment using the verified debt.
        next_step=next((s for s in plan.steps if s.kind=='create_next'),None)
        if next_step:
            legacy_next=next(s for s in legacy.steps if s.kind=='create_next')
            next_step.args['comment_template']=legacy_next.args['comment_template']
            next_step.text=legacy_next.text
        visit_checkout_steps(plan,mode)
    prepared.quote=quote
    prepared.summary=[f'Покупка и все денежные оплаты — в карточке визита {appt.dt:%d.%m.%Y %H:%M}.',*prepared.summary]
    alt._visit_checkout={'mode':mode,'plan':plan,'appt':appt,'offer':offer,'products':products,'record':record,
        'prepared':prepared,'base':base,'sale':base['sale'],'accounts':account_payments,'paid':0,'added':False,
        'redeemed':mode in ('service_advance','service_purchase'),'certificate_paid':False,'bridge_applied':False,'items':[],'cards':[],
        'member':offer.get('membership'),'balance_before':offer.get('before',offer.get('total')),
        'old_sale':previous.get('sale'),'card_number':previous.get('card_number','')}
    alt._closing=base
    return prepared


def context(alt,appt):
    ctx=getattr(alt,'_visit_checkout',None)
    if not ctx or (ctx['appt'].id,ctx['appt'].client_id,ctx['appt'].location_id)!=(appt.id,appt.client_id,alt.location_id):
        fail('Не подготовлены операции в карточке этого визита.')
    return ctx


async def unchanged(alt,ctx):
    alt._closing=ctx['base']
    alt._closing['sale']=ctx['sale']
    return await alt._unchanged()


async def add_products(alt,appt):
    ctx=context(alt,appt)
    if ctx['added']:fail('Товары уже добавлены в визит. Повтор запрещён.')
    if ctx['mode']=='advance_purchase' and not ctx['redeemed']:fail('Сначала списывается сеанс старого абонемента.')
    await unchanged(alt,ctx)
    codes=[]
    for product in ctx['products']:
        data=(await alt._request('GET',f'/loyalty/generate_code/{alt.location_id}/{product["product"]}'))['data']
        code=str(data.get('code') or '').strip()
        if not code or code in codes:fail('Не получены уникальные коды товаров лояльности.')
        codes.append(code)
    await append(alt,appt,ctx['record'],[product_line(p,p['amount'],n) for p,n in zip(ctx['products'],codes)])
    sale=await alt._sale(ctx['base']['document'])
    old={i['id']:i for i in ctx['sale']['state']['items']}
    additions=[i for i in sale['state']['items'] if i['id'] not in old]
    alt.last_result={'visit_document':ctx['base']['document'],'product_items':[i['id'] for i in additions]}
    if any(next((i for i in sale['state']['items'] if i['id']==key),None)!=value for key,value in old.items()) or sale['state']['payment_transactions']!=ctx['sale']['state']['payment_transactions'] or sale['state']['loyalty_transactions']!=ctx['sale']['state']['loyalty_transactions'] or len(additions)!=len(ctx['products']):
        fail('Состав текущего визита после добавления товаров не подтверждён. Повтор запрещён.')
    loyalty=await client_loyalty(alt,appt.client_id)
    for product,number in zip(ctx['products'],codes):
        items=[i for i in additions if i.get('good_id')==product['product'] and i.get('cost_to_pay_total')==product['amount'] and i.get('amount')==1]
        if len(items)!=1:fail('Товар или его цена в карточке визита отличаются от плана.')
        item=items[0]
        transaction=(await alt._request('GET',f'/storage_operations/goods_transactions/{alt.location_id}/{item["id"]}'))['data']
        if any(transaction.get(key)!=value for key,value in {'id':item['id'],'document_id':ctx['base']['document'],
                'company_id':alt.location_id,'client_id':appt.client_id,'good_id':product['product'],
                'master_id':product['staff'],'storage_id':product['storage'],'type_id':1}.items()) or transaction.get('deleted') or integer(transaction.get('cost'))!=product['amount'] or transaction.get('amount') not in (1,-1):
            fail('Покупка не подтверждена в документе текущего визита и карточке этого клиента.')
        try:
            sold_day=datetime.fromisoformat(transaction['create_date']).date()
        except (ValueError,TypeError,KeyError):
            fail('Не получена дата продажи товара внутри визита.')
        if sold_day!=appt.dt.date():fail('Дата продажи товара отличается от даты текущего визита.')
        rows=loyalty['abonements'] if ctx['mode'] in ('purchase','service_purchase','advance_purchase') else loyalty['certificates']
        issued=[r for r in rows if r.get('goods_transaction_id')==item['id'] and str(r.get('number') or '')==number and (r.get('type') or {}).get('id')==product['type']]
        if len(issued)!=1:fail('Не подтверждена выдача товара лояльности внутри текущего визита.')
        ctx['items'].append(item['id'])
        if ctx['mode'] in ('purchase','service_purchase','advance_purchase'):
            member=issued[0]
            offer=ctx['offer'].get('new',ctx['offer'])
            nominal=offer.get('nominal_total',offer['total'])
            if integer(member.get('united_balance',member.get('united_balance_services_count')))!=nominal:
                fail('Начальный остаток нового абонемента не подтверждён.')
            ctx['member']=member['id']
            alt.last_result.update(membership=member['id'],purchase_item=item['id'])
            if offer.get('bonus_visits'):
                # A bonus is granted only to this newly issued membership, inside
                # the journalled creation step. An uncertain POST is never retried.
                await alt._request('POST',f'/chains/{offer["chain"]}/loyalty/memberships/{member["id"]}/set_balance',
                                   json={'united_balance_services_count':offer['total']})
                fresh=(await client_loyalty(alt,appt.client_id))['abonements']
                selected=[m for m in fresh if m['id']==member['id'] and m.get('goods_transaction_id')==item['id']]
                if len(selected)!=1 or integer(selected[0].get('united_balance',selected[0].get('united_balance_services_count')))!=offer['total']:
                    fail('Бонус нового абонемента не подтверждён. Повтор запрещён.')
                alt.last_result.update(bonus_visits=offer['bonus_visits'],balance_before=offer['total'])
        else:
            ctx['cards'].append({'id':issued[0]['id'],'number':number,'amount':product['amount'],'item':item['id']})
    if due(sale)!=due(ctx['sale'])+sum(p['amount'] for p in ctx['products']):
        fail('Сумма товаров в текущем визите не совпала с планом.')
    ctx['sale'],ctx['added']=sale,True
    ctx['base']['sale']=sale


async def redeem(alt,appt):
    ctx=context(alt,appt)
    if (ctx['added'] if ctx['mode']=='advance_purchase' else not ctx['added']) or ctx['redeemed']:fail('Нарушен порядок списания сеанса в карточке визита.')
    before=await unchanged(alt,ctx)
    options=[p for p in before['payment_methods'] if p.get('slug')=='loyalty_abonement' and p.get('loyalty_abonement_id')==ctx['member'] and p.get('is_applicable') is True and p.get('applicable_count')==1]
    amount=ctx['offer'].get('core_amount',ctx['base']['prepared'].quote['due'])
    if len(options)!=1 or integer(options[0].get('applicable_amount'))!=amount:
        fail('Абонемент не покрывает ровно услугу текущего визита.')
    option=options[0]
    balance,total=membership_balance(option['loyalty_abonement'],effective_total=ctx['offer']['total'])
    if balance!=ctx['balance_before'] or total!=ctx['offer']['total']:fail('Остаток выбранного абонемента изменился.')
    payment={'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ctx['member']}}
    if option['loyalty_abonement'].get('number'):payment['number']=str(option['loyalty_abonement']['number'])
    await alt._request('POST',f'/locations/{alt.location_id}/sale/{ctx["base"]["document"]}/payment',json={'payment':payment})
    after=await alt._sale(ctx['base']['document'])
    old={r['id']:r for r in before['state']['loyalty_transactions']}
    added=[r for r in after['state']['loyalty_transactions'] if r['id'] not in old]
    alt.last_result={'document':ctx['base']['document'],'membership':ctx['member'],'transaction_ids':[r['id'] for r in added]}
    if before['state']['items']!=after['state']['items'] or before['state']['payment_transactions']!=after['state']['payment_transactions'] or any(next((r for r in after['state']['loyalty_transactions'] if r['id']==key),None)!=row for key,row in old.items()):
        fail('После списания сеанса изменились другие оплаты.')
    service_items=ctx['base']['sale']['state']['items']
    service_items=[i for i in service_items if i.get('service_id') and (not ctx['offer'].get('core_item') or i['id']==ctx['offer']['core_item'])]
    if len(service_items)!=1:fail('Не подтверждена единственная услуга для списания абонемента.')
    expected_due=due(before)-amount
    verify_membership_redemption({'method':payment['method'],'before':balance,'total':total,'amount':amount},after,added,ctx['base']['document'],service_item=service_items[0],expected_remaining=expected_due)
    ctx['sale'],ctx['redeemed']=after,True
    ctx['base']['sale']=after
    if ctx['mode'] in ('topup','advance','advance_purchase'):
        await refresh_old_after_redemption(alt,ctx)
    ctx['old_member']=ctx['member']
    return f'{balance-1}/{total}'


async def refresh_old_after_redemption(alt,ctx):
    """Old ledger embeds live counters: permit only our verified one-session delta."""
    expected=copy.deepcopy(ctx['old_sale'])
    for transaction in expected['state']['loyalty_transactions']:
        member=transaction.get('loyalty_abonement') or {}
        if member.get('id')==ctx['member']:
            if member.get('is_united_balance') is not True or member.get('united_balance')!=ctx['balance_before']:
                fail('Исходный остаток абонемента в старом документе не подтверждён.')
            member['united_balance']=ctx['balance_before']-1
    fresh=await alt._sale(ctx['offer']['document'])
    if state_fingerprint(fresh)!=state_fingerprint(expected):
        fail('После списания сеанса изменились другие данные старой покупки. Доплата остановлена.')
    ctx['old_sale']=fresh


def split_total(rows):
    """Altegio spreads one payment over unpaid items in kopeck parts (30769.23 + 19230.77); only their sum must be whole."""
    from decimal import Decimal,InvalidOperation
    try:
        parts=[Decimal(str(r.get('amount'))) for r in rows]
    except (InvalidOperation,TypeError):
        parts=[Decimal(-1)]
    if any(isinstance(r.get('amount'),bool) or not x.is_finite() or x<=0 or x!=x.quantize(Decimal('0.01')) for r,x in zip(rows,parts)):
        return None
    return integer(sum(parts),positive=True)


async def payment(alt,ctx,document,payload,targets,*,old_sale=False):
    await unchanged(alt,ctx)
    before=await alt._sale(document)
    expected=ctx['old_sale'] if old_sale else ctx['sale']
    if state_fingerprint(before)!=state_fingerprint(expected):fail('Документ оплаты изменился перед проводкой.')
    amount=integer(payload['amount'],positive=True)
    methods=[p for p in before['payment_methods'] if p.get('is_applicable') is True and all(p.get(k)==v for k,v in payload['method'].items())]
    if len(methods)!=1 or integer(methods[0].get('applicable_amount'))<amount or (methods[0].get('is_partial_allowed') is False and integer(methods[0].get('applicable_amount'))!=amount):
        fail('Способ оплаты или доступная сумма изменились.')
    key='payment_transactions' if payload['method']['slug']=='account' else 'loyalty_transactions'
    other='loyalty_transactions' if key=='payment_transactions' else 'payment_transactions'
    await alt._request('POST',f'/locations/{alt.location_id}/sale/{document}/payment',json={'payment':payload})
    after=await alt._sale(document)
    old={r['id']:r for r in before['state'][key]}
    additions=[r for r in after['state'][key] if r['id'] not in old]
    alt.last_result={'document':document,'transaction_ids':[r['id'] for r in additions]}
    if not additions or any(next((r for r in after['state'][key] if r['id']==identity),None)!=row for identity,row in old.items()) or before['state'][other]!=after['state'][other] or before['state']['items']!=after['state']['items']:
        fail('Не подтверждена отдельная операция оплаты. Повтор запрещён.')
    source='account_id' if key=='payment_transactions' else 'loyalty_certificate_id'
    if any(r.get(source)!=payload['method'][source] or r.get('document_id')!=document or r.get('sale_item_id') not in targets for r in additions) or split_total(additions)!=amount or due(after)!=due(before)-amount:
        fail('Сумма, касса/сертификат или позиция оплаты не подтверждены.')
    if key=='loyalty_transactions' and any(r.get('type_id')!=8 for r in additions):
        fail('Не подтверждено списание сертификата.')
    ctx['old_sale' if old_sale else 'sale']=after
    if not old_sale:ctx['base']['sale']=after
    return additions


async def check_card(alt,appt,card_id,balance):
    cards=(await client_loyalty(alt,appt.client_id))['certificates']
    matches=[c for c in cards if c['id']==card_id]
    if not matches and balance==0:
        cards=(await client_loyalty(alt,appt.client_id,certificate_statuses=['redeemed']))['certificates']
        matches=[c for c in cards if c['id']==card_id]
    if len(matches)!=1 or integer(matches[0].get('balance'))!=balance:
        fail('Не подтверждён точный остаток сертификата; повтор запрещён.')
    return matches[0]


async def pay_certificate(alt,appt):
    ctx=context(alt,appt)
    if ctx['mode']!='purchase' or not ctx['redeemed'] or ctx['certificate_paid']:fail('Нарушен порядок оплаты сертификатом.')
    card=ctx['offer']['certificate']
    if card:
        current=await check_card(alt,appt,card['id'],card['before'])
        if not certificate_valid(current) or str(current.get('number') or '')!=ctx['card_number']:fail('Сертификат изменился перед оплатой.')
        await payment(alt,ctx,ctx['base']['document'],{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':card['id']},'amount':card['amount'],'number':ctx['card_number']},set(ctx['items']))
        await check_card(alt,appt,card['id'],card['before']-card['amount'])
    for extra in ctx['offer'].get('extra_certificates',[]):
        # Owner 16.12.2026: every other whole prepayment certificate is spent on the same purchase.
        current=await check_card(alt,appt,extra['id'],extra['before'])
        if not certificate_valid(current) or str(current.get('number') or '')!=extra['number']:fail('Сертификат изменился перед оплатой.')
        await payment(alt,ctx,ctx['base']['document'],{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':extra['id']},'amount':extra['amount'],'number':extra['number']},set(ctx['items']))
        await check_card(alt,appt,extra['id'],extra['before']-extra['amount'])
    ctx['certificate_paid']=True


async def pay_deposit(alt,appt,args):
    ctx=context(alt,appt)
    planned=ctx['offer'].get('deposit') if ctx['mode']=='service_advance' else None
    if not planned or ctx.get('deposit_paid') or ctx['paid'] or not ctx['added'] or args!={'amount':planned['amount']}:
        fail('Нарушен порядок списания прежней предоплаты.')
    # The loyalty code lives only in the runtime closing context, never in the stored plan.
    live=[p for p in ctx['base']['payments'] if p['kind']=='pay_deposit']
    if len(live)!=1 or live[0]['method']!=planned['method'] or live[0]['amount']!=planned['amount']:
        fail('Прежняя предоплата изменилась перед списанием.')
    before=await unchanged(alt,ctx)
    services={i['id'] for i in before['state']['items'] if i.get('service_id')}
    payload={'method':planned['method'],'amount':planned['amount']}
    card=planned['method'].get('loyalty_certificate_id')
    if card:
        current=await check_card(alt,appt,card,planned['certificate_before'])
        if not certificate_valid(current) or str(current.get('number') or '')!=live[0].get('number'):fail('Сертификат предоплаты изменился.')
        payload['number']=live[0]['number']
    # Altegio spreads one payment over every unpaid item in proportion, the just-added certificate included.
    await payment(alt,ctx,ctx['base']['document'],payload,services|set(ctx['items']))
    if card:
        await check_card(alt,appt,card,planned['certificate_before']-planned['amount'])
    ctx['deposit_paid']=True


async def pay_account(alt,appt,args):
    ctx=context(alt,appt)
    if ctx['mode']=='service_advance' and ctx['offer'].get('deposit') and not ctx.get('deposit_paid'):
        fail('Сначала списывается прежняя предоплата.')
    spec=ctx['plan'].membership_purchase if ctx['mode']=='purchase' else ctx['plan'].membership_advance if ctx['mode'] in ('advance','service_advance','service_purchase','advance_purchase') else ctx['plan'].membership_topup
    if not ctx['redeemed'] or (ctx['mode']=='purchase' and not ctx['certificate_paid']) or ctx['paid']>=len(ctx['accounts']) or args!=spec['payments'][ctx['paid']]:
        fail('Нарушен порядок денежной оплаты текущего визита.')
    if ctx['mode']=='advance_purchase' and not ctx['added']:fail('Сначала новый абонемент добавляется в визит.')
    service_first=ctx['mode']=='service_purchase' and ctx['paid']<len(spec['service_payments'])
    if ctx['mode']=='service_purchase' and service_first==ctx['added']:
        # The service is paid before the membership is added, so no payment is split onto both.
        fail('Нарушен порядок: сначала оплата услуги, затем абонемент и его оплата.')
    p=ctx['accounts'][ctx['paid']]
    before=await unchanged(alt,ctx)
    matches=[m for m in before['payment_methods'] if m.get('account_id')==p['method']['account_id'] and m.get('slug')=='account']
    if len(matches)!=1 or (matches[0].get('account') or {}).get('is_cash') is not p['cash']:fail('Тип кассы изменился.')
    targets=set(ctx['items'])
    if service_first:
        targets={i['id'] for i in before['state']['items'] if i.get('service_id')}
    elif ctx['mode']=='service_advance':
        targets.update(i['id'] for i in before['state']['items'] if i.get('service_id'))
    elif ctx['mode']=='topup':
        targets.update(ctx['offer'].get('addon_items',[]))
    await payment(alt,ctx,ctx['base']['document'],{'method':p['method'],'amount':p['amount']},targets)
    ctx['paid']+=1


async def apply_topup(alt,appt):
    ctx=context(alt,appt)
    if ctx['mode']!='topup' or not ctx['redeemed'] or ctx['paid']!=len(ctx['accounts']) or ctx['bridge_applied'] or due(ctx['sale'])!=0:
        fail('Доплата в текущем визите ещё не оплачена или уже зачтена.')
    offer=ctx['offer']
    applied=0;balances=[]
    for card in ctx['cards']:
        current=await check_card(alt,appt,card['id'],card['amount'])
        if not certificate_valid(current):fail('Сертификат доплаты не активен.')
        # Only the old selected membership item may remain unpaid in that document.
        old=await alt._sale(offer['document'])
        if item_debt(old,offer['item'])[0]!=due(old):fail('Изменилось распределение долга старого абонемента.')
        amount=min(card['amount'],due(old))
        if amount:
            await payment(alt,ctx,offer['document'],{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':card['id']},'amount':amount,'number':card['number']},{offer['item']},old_sale=True)
        await check_card(alt,appt,card['id'],card['amount']-amount)
        balances.append({'id':card['id'],'balance':card['amount']-amount})
        applied+=amount
    if item_debt(ctx['old_sale'],offer['item'])[0]!=offer['debt']:fail('После доплаты долг не совпал с проверенным отчётом.')
    if sum(c['amount'] for c in ctx['cards'])-applied!=offer.get('excess',0):fail('Остаток переплаты на сертификатах не совпал с планом.')
    alt.last_result={**(alt.last_result or {}),'certificate_balances':balances,'debt_after':offer['debt'],'excess':offer.get('excess',0)}
    ctx['bridge_applied']=True


async def finish(alt,appt):
    ctx=context(alt,appt)
    if not ctx['redeemed'] or ctx['paid']!=len(ctx['accounts']) or (ctx['mode']=='purchase' and not ctx['certificate_paid']) or (ctx['mode']=='topup' and not ctx['bridge_applied']):
        fail('Операции оплаты в карточке визита не завершены.')
    await unchanged(alt,ctx)
    expected=ctx['offer']['debt'] if ctx['mode'] in ('purchase','service_purchase','advance_purchase') else 0
    if due(ctx['sale'])!=expected:fail('Остаток документа текущего визита не совпал с планом.')
    current_members=(await client_loyalty(alt,appt.client_id))['abonements']
    selected=[m for m in current_members if m['id']==ctx['member']]
    exhausted_hidden=ctx['mode']=='advance' and ctx['balance_before']==1 and not selected
    if ctx['mode'] in ('service_purchase','advance_purchase'):
        new_total=ctx['offer'].get('new',ctx['offer'])['total']
        before={m['id']:m['balance'] for m in ctx['offer']['existing_memberships']}
        old=ctx.get('old_member')
        after={m['id']:m.get('united_balance',m.get('united_balance_services_count')) for m in current_members if m['id'] not in (ctx['member'],old)}
        if ctx['mode']=='advance_purchase':
            # The used-up old membership may be hidden from the active list; if listed it must be at 0.
            leftover=[m for m in current_members if m['id']==old]
            if any(integer(m.get('united_balance',m.get('united_balance_services_count')))!=0 for m in leftover):
                fail('После списания не подтверждён нулевой остаток старого абонемента.')
            if state_fingerprint(await alt._sale(ctx['offer']['document']))!=state_fingerprint(ctx['old_sale']):
                fail('После списания изменился документ старого абонемента.')
        if len(selected)!=1 or integer(selected[0].get('united_balance',selected[0].get('united_balance_services_count')))!=new_total or before!=after:
            fail('После оплаты не подтверждён новый абонемент без списания сеанса или изменились другие абонементы.')
        cards=(await client_loyalty(alt,appt.client_id))['certificates']
        if {c['id']:c['balance'] for c in cards}!={c['id']:c['balance'] for c in ctx['offer']['existing_certificates']}:
            fail('При открытии абонемента изменились сертификаты клиента.')
    elif ctx['mode']=='service_advance':
        before={m['id']:m['balance'] for m in ctx['offer']['existing_memberships']}
        after={m['id']:m.get('united_balance',m.get('united_balance_services_count')) for m in current_members}
        if ctx['member'] is not None or before!=after:
            fail('При оплате услуги изменились абонементы клиента.')
    elif exhausted_hidden:
        uses=[t for t in ctx['sale']['state']['loyalty_transactions'] if t.get('loyalty_abonement_id')==ctx['member']]
        method=ctx['base']['prepared'].quote['payments'][0]
        service=next(i for i in ctx['sale']['state']['items'] if i.get('service_id'))
        verify_membership_redemption(method,ctx['sale'],uses,ctx['base']['document'],service_item=service,expected_remaining=0)
    elif len(selected)!=1 or integer(selected[0].get('united_balance',selected[0].get('united_balance_services_count')))!=ctx['balance_before']-1:
        fail('После оплаты не подтверждён итоговый остаток выбранного абонемента.')
    extra={}
    prepayment=ctx['plan'].reported_prepayment
    if ctx['mode'] in ('advance','service_advance'):
        if ctx['mode']=='advance' and state_fingerprint(await alt._sale(ctx['offer']['document']))!=state_fingerprint(ctx['old_sale']):
            fail('После списания изменился документ старого абонемента. Предоплата не переносится на него.')
        for card in ctx['cards']:
            await check_card(alt,appt,card['id'],card['amount'])
        prepayment=ctx['offer']['advance']
        extra['certificate_ids']={c['id'] for c in ctx['cards']}
        cards=(await client_loyalty(alt,appt.client_id))['certificates']
        deposit=ctx['offer'].get('deposit') if ctx['mode']=='service_advance' else None
        spent=deposit['amount'] if deposit and deposit['method'].get('loyalty_certificate_id') else 0
        for old in ctx['offer']['existing_certificates']:
            expected=old['balance']-(spent if deposit and old['id']==deposit['method'].get('loyalty_certificate_id') else 0)
            if expected!=old['balance']:
                await check_card(alt,appt,old['id'],expected)
                continue
            found=[c for c in cards if c['id']==old['id']]
            if len(found)!=1 or found[0]['balance']!=old['balance']:
                fail('Изменился прежний остаток сертификата клиента.')
    if ctx['mode']=='topup' and ctx['offer'].get('excess'):
        prepayment=ctx['offer']['prepayment_after']
        ids={c['id'] for c in ctx['cards']}|{c['id'] for c in ctx['offer']['financial_before'].get('certificates',[])}
        extra['certificate_ids']=ids
    finance=await financial_context(alt,await alt._raw_record(appt.id),None if exhausted_hidden else ctx['member'],None if exhausted_hidden or ctx['mode']=='service_advance' else ctx['offer']['debt'],None if ctx['mode'] in ('service_purchase','advance_purchase') else prepayment,
                                    prepayment_is_snapshot=ctx['mode'] in ('advance','service_advance') or (ctx['mode']=='topup' and bool(ctx['offer'].get('excess'))),**extra)
    ctx['prepared'].quote=dict(ctx['prepared'].quote,financial_context=finance)
    ctx['base']['prepared']=ctx['prepared']
    ctx['base']['payments']=[]
    ctx['base']['next_index']=0
    if ctx['mode'] in ('purchase','service_purchase','advance_purchase'):
        ctx['base']['approved_goods_debt']={'item':ctx['items'][0],'amount':expected}
    alt._closing=ctx['base']
