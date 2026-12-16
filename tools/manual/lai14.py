# Owner 14.12: Лайло (Фуркат) — last session of AB 4852232; pledge 447 240 transfer: certificate 450 000 sold at 447 240, then balance set to 447 240.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_checkout import bridge_products
from visit_goods import append, product_line, read
LOC,RID,ABID,AMT,ACC=1095098,687397484,4852232,447240,2218806
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and not raw.get('goods_transactions')
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]
    assert len(ab)==1 and ab[0]['loyalty_abonement_id']==ABID
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ABID},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    assert await due(a,doc)==0
    prods=await bridge_products(a,450000,raw['staff_id']); assert len(prods)==1 and prods[0]['amount']==450000,prods
    p=prods[0]; code=str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{p["product"]}'))['data']['code'])
    ap=await a.get_appointment(RID)
    await append(a,ap,await read(a,ap),[product_line(p,AMT,code)])
    d=await due(a,doc); print('due',d); assert d==AMT
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':AMT}})
    assert await due(a,doc)==0
    l=await client_loyalty(a,raw['client']['id'])
    c=[x for x in l['certificates'] if str(x.get('number'))==code]; print('cert',[(x['id'],x.get('balance'),x.get('number')) for x in c])
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    print('att',(await a._raw_record(RID))['attendance'],'AB',[(m['id'],m['balance_string']) for m in l['abonements']])
asyncio.run(main())
