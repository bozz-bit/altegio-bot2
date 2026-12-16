# Owner 14.12 «Да»: admin prepayment without a certificate stays as visit debt. Generic manual close:
# close14g.py LOC RID 'JSON' [go]; JSON: {"price":{"sid":p},"addons":[{"name":..,"price":..}],"pledge":N,"pays":[[account_id,amount]],"left":N}
import asyncio,sys,json,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_addons import ensure_addons
from visit_checkout import bridge_products
from visit_goods import append, product_line, read, save_attendance
LOC,RID,SPEC=int(sys.argv[1]),int(sys.argv[2]),json.loads(sys.argv[3])
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    s=await a._sale(doc); assert not s['state']['payment_transactions'] and (SPEC.get('allow_loyalty') or not s['state']['loyalty_transactions'])
    if SPEC.get('price'):
        rec=await read(a,ap); ch=copy.deepcopy(rec)
        for i in ch['attendance_service_items']:
            p=SPEC['price'].get(str(i['service_id']))
            if p is not None: i.update(cost_per_unit=p,manual_cost=p,discount_percent=0)
        await save_attendance(a,ch,'attendance_service_items'); ap=await a.get_appointment(RID)
    if SPEC.get('addons'): ap=await ensure_addons(a,ap,Store('data/bot.sqlite3'),SPEC['addons'])
    if SPEC.get('pledge'):
        prods=await bridge_products(a,SPEC['pledge'],raw['staff_id'])
        codes=[str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{p["product"]}'))['data']['code']) for p in prods]
        await append(a,ap,await read(a,ap),[product_line(p,p['amount'],n) for p,n in zip(prods,codes)])
    if SPEC.get('ab'):
        s=await a._sale(doc); ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable') and m['loyalty_abonement_id']==SPEC['ab']]
        assert len(ab)==1,ab
        await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':SPEC['ab']},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    for cid,amt in SPEC.get('certs',[]):
        from loyalty_data import client_loyalty
        l=await client_loyalty(a,raw['client']['id']); c=[x for x in l['certificates'] if x['id']==cid]; assert len(c)==1 and float(c[0]['balance'])>=amt,c
        await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':cid},'amount':amt,'number':c[0].get('number')}})
    total=sum(x for _,x in SPEC['pays'])+SPEC.get('left',0)
    d=await due(a,doc); s=await a._sale(doc); print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']],'due',d)
    assert d==total,(d,total)
    for acc,amt in SPEC['pays']:
        await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':acc},'amount':amt}})
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    s=await a._sale(doc)
    print('att',(await a._raw_record(RID))['attendance'],'pays',[t['amount'] for t in s['state']['payment_transactions']],'left',await due(a,doc))
asyncio.run(main())
