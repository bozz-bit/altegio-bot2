# Owner 14.12 «Да, проводи»: Табассум (Kristall) 13.12 — Комплекс 6 -> Комплекс 5 at the report's «дорогой прайс» 1 260 000; Бритье 100 000 stays.
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_goods import read, save_attendance
LOC,RID,OLD,NEW,PRICE=1304220,688314736,11855867,11855877,1260000
async def main():
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID)
    raw=await a._raw_record(RID); doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    s=await a._sale(doc); assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    rec=await read(a,ap); items=rec['attendance_service_items']
    print([(i['service_id'],i['cost_per_unit']) for i in items])
    hit=[i for i in items if i['service_id']==OLD]; assert len(hit)==1 and len(items)==2
    if 'go' not in sys.argv: return
    ch=copy.deepcopy(rec)
    for i in ch['attendance_service_items']:
        if i['service_id']==OLD: i.update(service_id=NEW,cost_per_unit=PRICE,manual_cost=PRICE,discount_percent=0)
    await save_attendance(a,ch,'attendance_service_items')
    after=await a.get_appointment(RID); s=await a._sale(doc)
    print('after',[(x['name'],x['price']) for x in after.services],[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']])
asyncio.run(main())
