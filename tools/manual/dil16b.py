# continue: session already redeemed. Attend, sell cert 920 000, pay QR.
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import product_line, read, save_attendance
from loyalty_data import client_loyalty
L,R,ACC=1309806,688521559,2654567
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=L); r=await a._raw_record(R)
    doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and await due(a,doc)==0
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    try: await a._request('PUT',f'/record/{L}/{R}',json=body)
    except Exception as e: print('PUT att ERR',repr(e)[:150])
    print('att',(await a._raw_record(R))['attendance'])
    ap=await a.get_appointment(R)
    for prod in await bridge_products(a,920000,r['staff_id']):
        code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{prod["product"]}'))['data']['code'])
        rec=copy.deepcopy(await read(a,ap,keep_goods=True)); rec['attendance_good_items']=rec['attendance_good_items']+[product_line(prod,prod['amount'],code)]
        await save_attendance(a,rec,'attendance_good_items')
    d=await due(a,doc); print('due with cert',d); assert d==920000,d
    await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':920000}})
    l=await client_loyalty(a,r['client']['id'])
    print('att',(await a._raw_record(R))['attendance'],'left',await due(a,doc),'AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']],'certs',[(c['id'],c['balance']) for c in l['certificates'] if c['balance']])
asyncio.run(main())
