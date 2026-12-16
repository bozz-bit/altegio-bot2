# Ирода (Наманган) 14.12: promo 200 000 on «+ предоплата» = admin cert 50 000 (3491777) + cash 150 000; AB Комплекс 1 x5 money 1 000 000 cash as pledge certificate.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import append, product_line, read
LOC,RID,CASH,CERT=1309806,688373265,2654566,3491777
async def main():
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    s=await a._sale(doc); assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and len(s['state']['items'])==2
    prods=await bridge_products(a,1000000,raw['staff_id'])
    codes=[str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{p["product"]}'))['data']['code']) for p in prods]
    await append(a,ap,await read(a,ap),[product_line(p,p['amount'],n) for p,n in zip(prods,codes)])
    s=await a._sale(doc); print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']])
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':CERT},'amount':50000}})
    s=await a._sale(doc); due=[m.get('applicable_amount') for m in s['payment_methods'] if m.get('account_id')==CASH][0]; print('due',due); assert due==1150000
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':CASH},'amount':1150000}})
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    s=await a._sale(doc)
    print('att',(await a._raw_record(RID))['attendance'],'pays',[t['amount'] for t in s['state']['payment_transactions']],'loy',[t['amount'] for t in s['state']['loyalty_transactions']],'due',[m.get('applicable_amount') for m in s['payment_methods'] if m.get('account_id')==CASH])
asyncio.run(main())
