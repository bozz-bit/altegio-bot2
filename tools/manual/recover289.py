import asyncio,sys,json
from datetime import datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio,Prepared
from storage import Store
from visit_closing import due,source_fingerprint
from visit_checkout import check_card
from loyalty_data import client_loyalty
from financial_context import financial_context

LOC,APPT,DOC=1345570,686994419,784951721
CERT_ITEM,SERV_ITEM,ZERO_ITEM,NEWBAL,CASH=657814022,909564093,908925492,400000,600000
APPLY='--apply' in sys.argv

def fail(m):raise SystemExit('STOP: '+m)

async def main():
    store=Store('data/bot.sqlite3')
    body=json.loads([r for r in store.db.execute('select body from plans order by rowid desc limit 60') if str(APPT) in r[0]][0][0])
    q=body['execution_quote'];target=q['next']
    state=store.db.execute('SELECT state FROM executions WHERE location=? AND appointment=?',(LOC,APPT)).fetchone()
    events=store.db.execute('SELECT step,kind,state FROM events WHERE location=? AND appointment=? ORDER BY rowid',(LOC,APPT)).fetchall()
    if state[0]!='needs_review' or events!=[(1,'add_visit_topup_certificates','started'),(1,'add_visit_topup_certificates','done'),(2,'pay_visit_deposit','started')]:
        fail(f'journal {state} {events}')
    alt=Altegio(location_id=LOC)
    raw=await alt._raw_record(APPT);appt=alt._appointment(raw)
    if appt.client_id!=body['client_id'] or appt.attendance not in (1,2) or appt.deleted:fail('record changed')
    print('source match',source_fingerprint(raw)==q['source'])
    sale=await alt._sale(DOC);st=sale['state']
    items={i['id']:i for i in st['items']}
    if set(items)!={CERT_ITEM,SERV_ITEM,ZERO_ITEM} or items[CERT_ITEM]['cost_to_pay_total']!=NEWBAL or items[SERV_ITEM]['cost_to_pay_total']!=250000 or items[ZERO_ITEM]['cost_to_pay_total']!=0:fail('items')
    lt=st['loyalty_transactions']
    OLD=lt[0]['loyalty_certificate_id'] if lt else None
    if {t['id'] for t in lt}!={183357582,183357583} or round(sum(t['amount'] for t in lt),2)!=CASH//12 or any(t['loyalty_certificate_id']!=OLD or t['type_id']!=8 for t in lt) or OLD in (None,3485948):fail('loyalty tx')
    print('old cert',OLD)
    pay=st['payment_transactions']
    print('due',due(sale),'cash tx',[(t['id'],t['amount'],t.get('account_id')) for t in pay])
    if not pay:
        if due(sale)!=CASH:fail('due')
        methods=[m for m in sale['payment_methods'] if m.get('slug')=='account' and m.get('is_applicable') is True and (m.get('account') or {}).get('is_cash') is True]
        print('cash methods',[(m.get('account_id'),(m.get('account') or {}).get('title')) for m in methods])
        if len(methods)!=1 or methods[0].get('applicable_amount')<CASH:fail('cash method')
        ACC=methods[0]['account_id']
        await check_card(alt,appt,OLD,0)
        if not APPLY:print('DRY: would pay cash',CASH,'to',ACC);return
        store.event(LOC,APPT,3,'pay_visit_account','started')
        await alt._request('POST',f'/locations/{LOC}/sale/{DOC}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':CASH}})
        sale=await alt._sale(DOC);st=sale['state'];pay=st['payment_transactions']
        if due(sale)!=0 or round(sum(t['amount'] for t in pay),2)!=CASH or any(t.get('account_id')!=ACC or t.get('sale_item_id') not in items for t in pay) or {t['id'] for t in st['loyalty_transactions']}!={183357582,183357583}:
            fail('cash not confirmed: '+json.dumps(pay))
        store.result(LOC,APPT,3,{'document':DOC,'transaction_ids':[t['id'] for t in pay]})
        store.event(LOC,APPT,3,'pay_visit_account','done')
        print('cash paid',[(t['id'],t['amount'],t['sale_item_id']) for t in pay])
    elif due(sale)!=0 or round(sum(t['amount'] for t in pay),2)!=CASH:fail('unexpected cash state')
    loyalty=await client_loyalty(alt,appt.client_id)
    new=[c for c in loyalty['certificates'] if c.get('goods_transaction_id')==CERT_ITEM]
    print('new cert',[(c['id'],c['balance']) for c in new])
    if len(new)!=1:fail('new certificate not found')
    await check_card(alt,appt,new[0]['id'],NEWBAL)
    finance=await financial_context(alt,raw,None,None,NEWBAL,certificate_ids={new[0]['id']},prepayment_is_snapshot=True)
    dt=datetime.fromisoformat(target['dt']);service=body['steps'][-1]['args']['service']
    alt._next_services=await alt._booking_services([s['id'] for s in appt.services],service)
    alt._technical_break=target['technical_break'];alt._next_records=await alt.list_appointments(dt.date())
    if any(a.client_id==appt.client_id and a.dt==dt and a.attendance!=-1 for a in alt._next_records):fail('next exists')
    if [{'id':s['id'],'price':s['price']} for s in alt._next_services]!=target['services'] or alt._booking_duration(target['staff'])!=target['duration']:fail('next service changed')
    staff=await alt.team_members()
    if target['waiting'] and not alt.is_waiting_list(staff.get(target['staff'],'')):fail('waiting list')
    print('next ok',target['dt'],staff.get(target['staff']),service)
    if not APPLY:print('DRY done');return
    prepared=Prepared(target['staff'],service,dt,target['waiting'],quote=dict(q,financial_context=finance))
    alt._closing={'appointment':appt,'source':q['source'],'sale':sale,'document':DOC,'payments':[],'next_index':0,'prepared':prepared,'duration':target['duration'],'guest':False}
    alt._visit_checkout=None
    store.event(LOC,APPT,4,'mark_attended','started')
    await alt.mark_attended(appt)
    store.event(LOC,APPT,4,'mark_attended','done')
    store.event(LOC,APPT,5,'create_next','started')
    await alt.create_appointment(appt,prepared.team_member_id,service,dt,'пред 400000','waiting')
    store.result(LOC,APPT,5,alt.last_result)
    store.event(LOC,APPT,5,'create_next','done')
    store.finish(LOC,APPT,'done')
    print('DONE',alt.last_result)
asyncio.run(main())
