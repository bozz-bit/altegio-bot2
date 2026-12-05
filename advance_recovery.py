"""Supervised completion after verified advance receipt; never repeats any money step."""
import copy
import json
from datetime import datetime

from altegio import Prepared
from financial_context import financial_context,item_debt
from loyalty_data import client_loyalty
from recovery import _confirmed_plan
from visit_checkout import check_card
from visit_closing import due,fail,source_fingerprint,state_fingerprint,verify_membership_redemption


async def recover_advance_checkout(store,alt,key,owner,chat,*,apply=False):
    p=_confirmed_plan(store,key,owner,chat);q=p.execution_quote or {};offer=q.get('advance') or {}
    kinds=[s.kind for s in p.steps]
    if not p.membership_advance or p.location_id!=alt.location_id or kinds[-2:]!=['mark_attended','create_next'] or (q.get('visit_checkout') or {}).get('mode')!='advance':
        fail('Для этого плана восстановление предоплаты не разрешено.')
    mark=len(kinds)-1
    expected=[row for n,k in enumerate(kinds[:mark-1],1) for row in ((n,k,'started'),(n,k,'done'))]+[(mark,'mark_attended','started')]
    state=store.db.execute('SELECT state FROM executions WHERE location=? AND appointment=?',(alt.location_id,p.appointment_id)).fetchone()
    events=store.db.execute('SELECT step,kind,state FROM events WHERE location=? AND appointment=? ORDER BY rowid',(alt.location_id,p.appointment_id)).fetchall()
    if not state or state[0]!='needs_review' or events!=expected:
        fail('Журнал изменён; повтор финансовых шагов запрещён.')
    results={n:json.loads(b) for n,b in store.db.execute('SELECT step,body FROM execution_results WHERE location=? AND appointment=?',(alt.location_id,p.appointment_id))}
    original_request=alt._request;writes=set()
    async def guarded(method,path,**kw):
        if method=='GET':return await original_request(method,path,**kw)
        body=kw.get('json') or {};target=q['next']
        allowed_attendance=path==f'/locations/{alt.location_id}/appointments/{p.appointment_id}/attendance' and body=={'attendance':1}
        expected_services=[{'id':s['id'],'cost':s['price'],'first_cost':s['price'],'discount':0} for s in target['services']]
        allowed_next=path==f'/locations/{alt.location_id}/appointments' and body.get('client')=={'id':p.client_id} and body.get('datetime')==target['dt'] and body.get('staff_id')==target['staff'] and body.get('attendance')==0 and body.get('comment')==f"пред {offer['advance']}" and body.get('services')==expected_services and body.get('seance_length')==target['duration']
        if not apply or method!='POST' or path in writes or not (allowed_attendance or allowed_next):
            fail('Восстановление разрешает только статус визита и уже проверенную следующую запись. Оплаты запрещены.')
        writes.add(path)
        return await original_request(method,path,**kw)
    alt._request=guarded
    try:
        raw=await alt._raw_record(p.appointment_id);appt=alt._appointment(raw)
        if appt.client_id!=p.client_id or appt.attendance not in (1,2) or appt.deleted or source_fingerprint(raw)!=q['source']:
            fail('Текущий визит изменился после подтверждённого плана.')
        await alt._single_visit(appt.id)
        sale=await alt._sale(q['document']);product_ids=results[1]['product_items']
        products=[i for i in sale['state']['items'] if i['id'] in product_ids]
        services=[i for i in sale['state']['items'] if i.get('service_id')]
        if len(services)!=1 or len(products)!=len(q['visit_checkout']['products']) or due(sale)!=0:
            fail('Состав и полная оплата текущего визита не подтверждены.')
        txs=sale['state']['loyalty_transactions'];payment=q['payments'][0]
        if {t['id'] for t in txs}!=set(results[2]['transaction_ids']):fail('Изменился журнал списания старого абонемента.')
        balance=verify_membership_redemption(payment,sale,txs,q['document'],service_item=services[0],expected_remaining=0)
        cash=sale['state']['payment_transactions'];cash_ids={i for n in range(3,mark) for i in results[n]['transaction_ids']}
        requests=q['visit_checkout']['payments'];expected_accounts={}
        for row in requests:
            account=row['method']['account_id'];expected_accounts[account]=expected_accounts.get(account,0)+row['amount']
        actual_accounts={}
        for row in cash:
            if row.get('sale_item_id') not in product_ids or row.get('document_id')!=q['document']:fail('Платёж относится к другой позиции.')
            account=row.get('account_id');actual_accounts[account]=actual_accounts.get(account,0)+row['amount']
        if {r['id'] for r in cash}!=cash_ids or actual_accounts!=expected_accounts or sum(r['amount'] for r in cash)!=offer['advance']:
            fail('Не подтверждены сумма, касса и единственность уже принятой предоплаты.')
        reconstructed=copy.deepcopy(sale)
        reconstructed['state']['items']=[i for i in reconstructed['state']['items'] if i['id'] not in product_ids]
        reconstructed['state']['payment_transactions']=[];reconstructed['state']['loyalty_transactions']=[]
        if state_fingerprint(reconstructed)!=q['state']:fail('Помимо подтверждённых операций изменились другие данные визита.')
        loyalty=await client_loyalty(alt,appt.client_id);cards=[]
        for product in q['visit_checkout']['products']:
            matching_items=[i for i in products if i.get('good_id')==product['product']]
            if len(matching_items)!=1:fail('Товар сертификата не найден однозначно.')
            item=matching_items[0]
            if (item.get('good_id'),item.get('cost_to_pay_total'),item.get('amount'))!=(product['product'],product['amount'],1):
                fail('Цена или товар сертификата отличаются от плана.')
            matches=[c for c in loyalty['certificates'] if c.get('goods_transaction_id')==item['id'] and (c.get('type') or {}).get('id')==product['type']]
            if len(matches)!=1:fail('Сертификат текущего визита не найден однозначно.')
            await check_card(alt,appt,matches[0]['id'],product['amount']);cards.append(matches[0]['id'])
        for previous in offer['existing_certificates']:
            matches=[c for c in loyalty['certificates'] if c['id']==previous['id']]
            if len(matches)!=1 or matches[0]['balance']!=previous['balance']:fail('Изменился прежний остаток сертификата.')
        old=await alt._sale(offer['document']);old_before=copy.deepcopy(old)
        for tx in old_before['state']['loyalty_transactions']:
            member=tx.get('loyalty_abonement') or {}
            if member.get('id')==offer['membership']:
                if member.get('united_balance')!=0:fail('Остаток старого абонемента не нулевой.')
                member['united_balance']=1
        if state_fingerprint(old_before)!=offer['state'] or item_debt(old,offer['item'])[0]!=offer['debt']:
            fail('Деньги или состав старой покупки изменились после проверки.')
        members=[m for m in loyalty['abonements'] if m['id']==offer['membership']]
        if members and (len(members)!=1 or members[0].get('united_balance',members[0].get('united_balance_services_count'))!=0):
            fail('Конечный остаток старого абонемента не подтверждён.')
        finance=await financial_context(alt,raw,offer['membership'] if members else None,offer['debt'] if members else None,offer['advance'],certificate_ids=set(cards),prepayment_is_snapshot=True)
        target=q['next'];dt=datetime.fromisoformat(target['dt']);service=p.steps[-1].args['service']
        alt._next_services=await alt._booking_services([s['id'] for s in appt.services],service)
        alt._technical_break=target['technical_break'];alt._next_records=await alt.list_appointments(dt.date())
        if any(a.client_id==appt.client_id and a.dt==dt and a.attendance!=-1 for a in alt._next_records):fail('Следующая запись уже существует; новая не создаётся.')
        if [{'id':s['id'],'price':s['price']} for s in alt._next_services]!=target['services'] or alt._booking_duration(target['staff'])!=target['duration']:
            fail('Будущая услуга или длительность изменились.')
        staff=await alt.team_members()
        if target['waiting']:
            if not alt.is_waiting_list(staff.get(target['staff'],'')):fail('Не подтверждён лист ожидания.')
        elif target['staff'] not in await alt.working_masters(dt.date()) or not await alt.is_master_free(target['staff'],service,dt):
            fail('Подтверждённое окно больше не свободно.')
        manifest={'balance':balance,'advance':offer['advance'],'old_debt':offer['debt'],'certificates':cards,'next_at':target['dt'],'staff':target['staff']}
        if not apply:return manifest
        with store.db:
            changed=store.db.execute("UPDATE executions SET state='recovering' WHERE location=? AND appointment=? AND state='needs_review'",(alt.location_id,appt.id)).rowcount
            if changed!=1:fail('Восстановление уже начато другим процессом.')
        verified_quote=dict(q,financial_context=finance)
        prepared=Prepared(target['staff'],service,dt,target['waiting'],quote=verified_quote)
        alt._closing={'appointment':appt,'source':q['source'],'sale':sale,'document':q['document'],'payments':[],'next_index':0,'prepared':prepared,'duration':target['duration'],'guest':False}
        alt._visit_checkout=None
        try:
            await alt.mark_attended(appt)
            store.event(alt.location_id,appt.id,mark,'mark_attended','done')
            store.event(alt.location_id,appt.id,mark+1,'create_next','started')
            await alt.create_appointment(appt,prepared.team_member_id,service,dt,f"пред {offer['advance']}",'waiting')
            store.result(alt.location_id,appt.id,mark+1,alt.last_result)
            store.event(alt.location_id,appt.id,mark+1,'create_next','done')
            store.finish(alt.location_id,appt.id,'done')
            return dict(manifest,next_appointment_id=alt.last_result['next_appointment_id'])
        except Exception:
            store.finish(alt.location_id,appt.id,'needs_review');raise
    finally:alt._request=original_request
