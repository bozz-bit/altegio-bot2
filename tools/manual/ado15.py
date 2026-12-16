# Owner 15.12 «Да, открывай»: Адолат (Бухара 2) Комплекс 1 х3; based on Комола — open Комплекс 2 х7 4 029 480 below 1/3, redeem session, pay certs 230 000 + cash 950 000.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_goods import append, product_line, read
LOC,RID,GOOD,PRICE,CASH=1357307,688128883,25400505,1706100,2753856
CERTS={3453226:300000}
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=LOC); raw=await a._raw_record(RID)
    if not raw['services']:
        b={'staff_id':raw['staff_id'],'services':[{'id':11855873,'cost':605000,'first_cost':605000,'discount':0}],'client':{'id':raw['client']['id']},'datetime':raw['datetime'],
           'seance_length':raw['seance_length'],'comment':raw.get('comment') or '','attendance':raw['attendance'],'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
        try: await a._request('PUT',f'/record/{LOC}/{RID}',json=b)
        except Exception as e: print('put',e)
        raw=await a._raw_record(RID); print('svc',[(s['title'],s['cost']) for s in raw['services']]); assert raw['services']
    ap=await a.get_appointment(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and not raw.get('goods_transactions')
    l=await client_loyalty(a,raw['client']['id']); assert not l['abonements']
    staff={x['id'] for x in (await a._request('GET',f'/staff/{LOC}'))['data'] if not x.get('fired')}
    masters=set()
    for c in l['certificates']:
        if c['id'] in CERTS:
            tid=c.get('goods_transaction_id')
            tx=(await a._request('GET',f'/storage_operations/goods_transactions/{LOC}/{tid}'))['data'] if tid else {}
            masters.add(tx.get('master_id')); print('cert',c['id'],c['balance'],'master',tx.get('master_id'))
    m=list(masters)[0] if len(masters)==1 and list(masters)[0] in staff else raw['staff_id']
    print('AB master',m)
    st=[x for x in (await a._request('GET',f'/storages/{LOC}'))['data'] if x.get('for_sale')==1][0]['id']
    code=str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{GOOD}'))['data']['code'])
    await append(a,ap,await read(a,ap),[product_line({'product':GOOD,'unit':216760,'storage':st,'staff':m},PRICE,code)])
    s=await a._sale(doc); ab=[x for x in s['payment_methods'] if x.get('slug')=='loyalty_abonement' and x.get('is_applicable')]
    print('ab',[(x['loyalty_abonement_id'],x.get('applicable_amount')) for x in ab]); assert len(ab)==1
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ab[0]['loyalty_abonement_id']},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    d=await due(a,doc); print('due after redeem',d); assert d==PRICE,d
    l=await client_loyalty(a,raw['client']['id'])
    for cid,amt in CERTS.items():
        c=[x for x in l['certificates'] if x['id']==cid][0]
        await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':cid},'amount':amt,'number':c.get('number')}})
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':CASH},'amount':200000}})
    print('left',await due(a,doc))
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    l=await client_loyalty(a,raw['client']['id'])
    print('att',(await a._raw_record(RID))['attendance'],'AB',[(x['id'],x.get('balance_string')) for x in l['abonements']])
asyncio.run(main())
