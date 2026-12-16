# Шахзода (Самарканд 3) 14.12: AB Комплекс 1 x5 already added (item 658767523, master Умида = prepayment master). Finish: session, cert 300 000, click 787 000.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
LOC,RID,ITEM,CERT=1313025,684723873,658767523,3465532
def due(s): return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=LOC); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and due(s)==3267000
    l=await client_loyalty(a,raw['client']['id'])
    ab=[x for x in l['abonements'] if x.get('goods_transaction_id')==ITEM]; assert len(ab)==1; abid=ab[0]['id']
    cert=[x for x in l['certificates'] if x['id']==CERT]; assert len(cert)==1 and int(float(cert[0]['balance']))==300000
    m=[x for x in s['payment_methods'] if x.get('slug')=='loyalty_abonement' and x.get('loyalty_abonement_id')==abid and x.get('is_applicable')]; assert len(m)==1,m
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':abid},'number':(m[0].get('loyalty_abonement') or {}).get('number')}})
    s=await a._sale(doc); assert due(s)==2662000,due(s)
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':CERT},'amount':300000,'number':cert[0].get('number')}})
    s=await a._sale(doc); assert due(s)==2362000,due(s)
    acc=[x['account_id'] for x in s['payment_methods'] if x.get('slug')=='account' and 'асч' in ((x.get('account') or {}).get('title') or '')]; assert len(acc)==1,acc
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':acc[0]},'amount':787000}})
    s=await a._sale(doc); assert due(s)==1575000,due(s)
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    l=await client_loyalty(a,raw['client']['id'])
    print('att',(await a._raw_record(RID))['attendance'],'due',due(s),[(x['id'],x['balance_string']) for x in l['abonements']])
asyncio.run(main())
