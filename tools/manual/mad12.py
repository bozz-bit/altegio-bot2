# Owner 14.12 «Да, проводи»: Мадина (Сити Асель) 12.12 — Бритье 55 000 -> 55 200, pledge certificate 335 000, Click 761 200 to «Расчетный счет».
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import append, product_line, read, save_attendance
LOC,RID,ACC,TOTAL=1357306,688161180,2753855,761200
async def main():
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    s=await a._sale(doc); assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    rec=await read(a,ap); items=rec['attendance_service_items']
    print([(i['service_id'],i['cost_per_unit']) for i in items])
    br=[i for i in items if i['service_id']==12225983]; assert len(br)==1 and br[0]['cost_per_unit'] in (55000,55200)
    if br[0]['cost_per_unit']==55000:
        ch=copy.deepcopy(rec)
        for i in ch['attendance_service_items']:
            if i['service_id']==12225983: i.update(cost_per_unit=55200,manual_cost=55200,discount_percent=0)
        await save_attendance(a,ch,'attendance_service_items')
        ap=await a.get_appointment(RID)
    prods=await bridge_products(a,335000,raw['staff_id']); print('certs',[p['amount'] for p in prods])
    codes=[str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{p["product"]}'))['data']['code']) for p in prods]
    await append(a,ap,await read(a,ap),[product_line(p,p['amount'],n) for p,n in zip(prods,codes)])
    s=await a._sale(doc); print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']])
    acc=[m for m in s['payment_methods'] if m.get('slug')=='account' and m.get('account_id')==ACC]
    print('due',acc[0].get('applicable_amount')); assert acc[0].get('applicable_amount')==TOTAL
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':TOTAL}})
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    s=await a._sale(doc)
    print('att',(await a._raw_record(RID))['attendance'],'pays',[t['amount'] for t in s['state']['payment_transactions']],'due',[m.get('applicable_amount') for m in s['payment_methods'] if m.get('account_id')==ACC])
asyncio.run(main())
