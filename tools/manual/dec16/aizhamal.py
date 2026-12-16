# Owner 16.12: Айжамал — Зона L gift (100% discount), prepayment certificate 300 000 by card (Расчетный счет).
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import read,save_attendance,product_line
L,R,DOC,ACC=1285968,681784717,779060453,2604944
def due(s): return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('account_id')==ACC][0]
async def main():
    a=Altegio(location_id=L); ap=await a.get_appointment(R)
    s=await a._sale(DOC); assert not s['state']['payment_transactions'] and due(s)==332000
    rec=copy.deepcopy(await read(a,ap,keep_goods=True)); assert not rec['attendance_good_items']
    rec['attendance_service_items'][0].update(cost_per_unit=0,manual_cost=0)
    await save_attendance(a,rec,'attendance_service_items')
    s=await a._sale(DOC); print('due after gift',due(s)); assert due(s)==0
    prods=await bridge_products(a,300000,rec['staff_id']); assert sum(p['amount'] for p in prods)==300000
    rec=copy.deepcopy(await read(a,ap,keep_goods=True))
    rec['attendance_good_items']=[product_line(p,p['amount'],str((await a._request('GET',f'/loyalty/generate_code/{L}/{p["product"]}'))['data']['code'])) for p in prods]
    await save_attendance(a,rec,'attendance_good_items')
    s=await a._sale(DOC); print('items',[i.get('title') for i in s['state']['items']],'due',due(s)); assert due(s)==300000
    await a._request('POST',f'/locations/{L}/sale/{DOC}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':300000}})
    s=await a._sale(DOC); print('pays',[(t['amount'],t.get('sale_item_type')) for t in s['state']['payment_transactions']],'due',due(s)); assert due(s)==0
    await a._request('POST',f'/locations/{L}/appointments/{R}/attendance',json={'attendance':1})
    r=await a._raw_record(R); print('att',r['attendance'],'pf',r.get('paid_full'),[(x['title'],x['cost'],x.get('discount')) for x in r['services']])
asyncio.run(main())
