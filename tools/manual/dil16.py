# Дилдора Фергана 1309806 rec 688521559, owner 16.12 «создавай сертификат на 920 тыс и так закрой»: redeem Fergana AB 5696684, sell cert 920 000 paid by QR (account 2654567), attend.
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import product_line, read, save_attendance
from loyalty_data import client_loyalty
L,R,ABID,ACC=1309806,688521559,5696684,2654567
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=L); ap=await a.get_appointment(R); r=await a._raw_record(R)
    doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]
    assert len(ab)==1 and ab[0]['loyalty_abonement_id']==ABID
    await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ABID},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    print('due after redeem',await due(a,doc))
    for prod in await bridge_products(a,920000,r['staff_id']):
        code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{prod["product"]}'))['data']['code'])
        rec=copy.deepcopy(await read(a,ap,keep_goods=True)); rec['attendance_good_items']=rec['attendance_good_items']+[product_line(prod,prod['amount'],code)]
        await save_attendance(a,rec,'attendance_good_items')
    d=await due(a,doc); print('due with cert',d); assert d==920000,d
    await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':920000}})
    r=await a._raw_record(R)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    try: await a._request('PUT',f'/record/{L}/{R}',json=body)
    except Exception as e: print('PUT att ERR',repr(e)[:150])
    l=await client_loyalty(a,r['client']['id'])
    print('att',(await a._raw_record(R))['attendance'],'left',await due(a,doc),'AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']],'certs',[(c['id'],c['balance']) for c in l['certificates'] if c['balance']])
asyncio.run(main())
