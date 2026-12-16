# Диана (Нукус) 14.12: session from AB 5867980; 821 000 transfer to its debt; pledge 200 000 transfer for зона M/3 (sold by admin София).
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from financial_context import item_debt
from visit_checkout import bridge_products
from visit_goods import append, product_line, read
LOC,RID,ABID,GT,ABDOC,ACC=1350399,688364293,5867980,653559919,774354966,2739250
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=LOC); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]
    assert len(ab)==1 and ab[0]['loyalty_abonement_id']==ABID
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ABID},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    assert await due(a,doc)==0
    s2=await a._sale(ABDOC); assert item_debt(s2,GT)[0]==1641000
    await a._request('POST',f'/locations/{LOC}/sale/{ABDOC}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':821000}})
    print('ab debt',item_debt(await a._sale(ABDOC),GT)[0])
    prods=await bridge_products(a,200000,raw['staff_id']); assert sum(p['amount'] for p in prods)==200000
    codes=[str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{p["product"]}'))['data']['code']) for p in prods]
    ap=await a.get_appointment(RID)
    await append(a,ap,await read(a,ap),[product_line(p,p['amount'],n) for p,n in zip(prods,codes)])
    assert await due(a,doc)==200000
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':200000}})
    assert await due(a,doc)==0
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':'предоплата 200000 на аб зона M/3 921000 (продажа адм. София)','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    print('att',(await a._raw_record(RID))['attendance'],'codes',codes)
asyncio.run(main())
