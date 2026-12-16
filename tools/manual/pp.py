# pp.py LOC RID 'JSON': promo visit by report. JSON: {"price":P (promo price per report), "plus":true (promo->0 and «+ предоплата» at P, owner rule when a membership pledge is taken),
#  "pledge":N (certificate sold in visit), "pays":[[acc,amt]], "left":N (unpaid, e.g. admin prepayment without certificate)}
import asyncio,sys,json,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import product_line, read, save_attendance
L,R,SPEC=int(sys.argv[1]),int(sys.argv[2]),json.loads(sys.argv[3]); PLUS=11855866
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
def body(r,services,att):
    return {'staff_id':r['staff_id'],'services':services,'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],
            'comment':r.get('comment') or '','attendance':att,'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
async def main():
    a=Altegio(location_id=L); ap=await a.get_appointment(R); r=await a._raw_record(R)
    doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and len(r['services'])==1 and 'кция' in r['services'][0]['title']
    p=SPEC['price']; sv=r['services'][0]
    svcs=[{'id':sv['id'],'cost':0 if SPEC.get('plus') else p,'first_cost':0 if SPEC.get('plus') else p,'discount':0}]
    if SPEC.get('plus'): svcs.append({'id':PLUS,'cost':p,'first_cost':p,'discount':0})
    await a._request('PUT',f'/record/{L}/{R}',json=body(r,svcs,r['attendance']))
    if SPEC.get('pledge'):
        for prod in await bridge_products(a,SPEC['pledge'],r['staff_id']):
            code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{prod["product"]}'))['data']['code'])
            rec=copy.deepcopy(await read(a,ap,keep_goods=True)); rec['attendance_good_items']=rec['attendance_good_items']+[product_line(prod,prod['amount'],code)]
            await save_attendance(a,rec,'attendance_good_items')
    s=await a._sale(doc); d=await due(a,doc); print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']],'due',d)
    total=sum(x for _,x in SPEC['pays'])+SPEC.get('left',0); assert d==total,(d,total)
    for acc,amt in SPEC['pays']: await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':acc},'amount':amt}})
    r=await a._raw_record(R)
    await a._request('PUT',f'/record/{L}/{R}',json=body(r,[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],1))
    print('att',(await a._raw_record(R))['attendance'],'left',await due(a,doc))
asyncio.run(main())
