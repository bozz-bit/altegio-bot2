# Owner 16.12: Мумтозабегим — promo 500 000 (450 000 transfer + 50 000 left as debt), pledge certificate 1 000 000 transfer, sister's 300 000 untouched.
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import read,save_attendance,product_line
L,R,DOC,ACC,PREP=1188295,685966389,783788179,2406440,911161301
def due(s): return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('account_id')==ACC][0]
async def pay(a,amount):
    before=await a._sale(DOC)
    await a._request('POST',f'/locations/{L}/sale/{DOC}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':amount}})
    s=await a._sale(DOC); old={t['id'] for t in before['state']['payment_transactions']}
    new=[(t['amount'],t.get('sale_item_id'),t.get('sale_item_type')) for t in s['state']['payment_transactions'] if t['id'] not in old]
    print('paid',amount,'->',new,'due',due(s)); return s,new
async def main():
    a=Altegio(location_id=L); ap=await a.get_appointment(R)
    s=await a._sale(DOC); assert not s['state']['payment_transactions'] and due(s)==500000, due(s)
    rec=copy.deepcopy(await read(a,ap,keep_goods=True)); assert not rec['attendance_good_items']
    staff=rec['staff_id']
    prods=await bridge_products(a,1000000,staff); print('cert products',[p['amount'] for p in prods]); assert sum(p['amount'] for p in prods)==1000000
    for it in rec['attendance_service_items']:
        if it['id']==PREP: it['cost_per_unit']=0; it['manual_cost']=0
    lines=[]
    for p in prods:
        code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{p["product"]}'))['data']['code'])
        lines.append(product_line(p,p['amount'],code))
    rec['attendance_good_items']=lines
    await save_attendance(a,rec,'attendance_service_items'); 
    rec2=copy.deepcopy(await read(a,ap,keep_goods=True))
    if not rec2['attendance_good_items']:
        rec2['attendance_good_items']=lines; await save_attendance(a,rec2,'attendance_good_items')
    s=await a._sale(DOC); print('items',[(i['id'],i.get('title')) for i in s['state']['items']],'due',due(s)); assert due(s)==1000000
    s,new=await pay(a,1000000); assert due(s)==0 and all(t[2]=='good' for t in new)
    rec3=copy.deepcopy(await read(a,ap,keep_goods=True))
    for it in rec3['attendance_service_items']:
        if it['id']==PREP: it['cost_per_unit']=500000; it['manual_cost']=500000
    await save_attendance(a,rec3,'attendance_service_items')
    s=await a._sale(DOC); print('due after restore',due(s)); assert due(s)==500000
    s,new=await pay(a,450000); assert due(s)==50000 and all(t[2]=='service' for t in new)
    await a._request('POST',f'/locations/{L}/appointments/{R}/attendance',json={'attendance':1})
    r=await a._raw_record(R); print('att',r['attendance'],'pf',r.get('paid_full'))
asyncio.run(main())
