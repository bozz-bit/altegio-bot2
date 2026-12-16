# Owner rule 16.12: missing «пред админу» → leave that sum as service debt. debtclose.py LOC APPT DOC ACC SERVICE_PAY CERT PREP_ITEM|0
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import read,save_attendance,product_line
L,R,DOC,ACC,SPAY,CERT,PREP=map(int,sys.argv[1:8])
def due(s): return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('account_id')==ACC][0]
async def pay(a,amount,kind):
    before={t['id'] for t in (await a._sale(DOC))['state']['payment_transactions']}
    await a._request('POST',f'/locations/{L}/sale/{DOC}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':amount}})
    s=await a._sale(DOC); new=[(t['amount'],t.get('sale_item_type')) for t in s['state']['payment_transactions'] if t['id'] not in before]
    print('paid',amount,new,'due',due(s)); assert all(t[1]==kind for t in new) and sum(t[0] for t in new)==amount; return s
async def main():
    a=Altegio(location_id=L); ap=await a.get_appointment(R)
    s=await a._sale(DOC); assert not s['state']['payment_transactions']; svc=due(s); print('service due',svc)
    if CERT:
        rec=copy.deepcopy(await read(a,ap,keep_goods=True)); assert not rec['attendance_good_items']
        item=[i for i in rec['attendance_service_items'] if i['id']==PREP][0]; price=item['manual_cost']; assert price==svc
        item.update(cost_per_unit=0,manual_cost=0); await save_attendance(a,rec,'attendance_service_items')
        prods=await bridge_products(a,CERT,rec['staff_id']); assert sum(p['amount'] for p in prods)==CERT
        rec=copy.deepcopy(await read(a,ap,keep_goods=True))
        rec['attendance_good_items']=[product_line(p,p['amount'],str((await a._request('GET',f'/loyalty/generate_code/{L}/{p["product"]}'))['data']['code'])) for p in prods]
        await save_attendance(a,rec,'attendance_good_items')
        assert due(await a._sale(DOC))==CERT
        await pay(a,CERT,'good')
        rec=copy.deepcopy(await read(a,ap,keep_goods=True))
        [i for i in rec['attendance_service_items'] if i['id']==PREP][0].update(cost_per_unit=price,manual_cost=price)
        await save_attendance(a,rec,'attendance_service_items'); assert due(await a._sale(DOC))==svc
    s=await pay(a,SPAY,'service'); print('debt left',due(s))
    await a._request('POST',f'/locations/{L}/appointments/{R}/attendance',json={'attendance':1})
    r=await a._raw_record(R); print('att',r['attendance'],'pf',r.get('paid_full'))
asyncio.run(main())
