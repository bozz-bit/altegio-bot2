# Райхона 1309808 rec 681430247, owner 16.12 «Да, закрывай»: Зона S ×2 = 198 000; certs 3442750 (100k) + 3442751 (1k); transfer 200 000; new prepayment cert 103 000.
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import product_line, read, save_attendance
from loyalty_data import client_loyalty
L,R,ACC=1309808,681430247,2654571
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
def body(r,services,att):
    return {'staff_id':r['staff_id'],'services':services,'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],
            'comment':r.get('comment') or '','attendance':att,'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
async def main():
    a=Altegio(location_id=L); ap=await a.get_appointment(R); r=await a._raw_record(R)
    doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and len(r['services'])==1 and r['services'][0]['title']=='Зона S'
    sv=r['services'][0]
    await a._request('PUT',f'/record/{L}/{R}',json=body(r,[{'id':sv['id'],'cost':198000,'first_cost':198000,'discount':0}],r['attendance']))
    for prod in await bridge_products(a,103000,r['staff_id']):
        code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{prod["product"]}'))['data']['code'])
        rec=copy.deepcopy(await read(a,ap,keep_goods=True)); rec['attendance_good_items']=rec['attendance_good_items']+[product_line(prod,prod['amount'],code)]
        await save_attendance(a,rec,'attendance_good_items')
    s=await a._sale(doc); d=await due(a,doc); print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']],'due',d); assert d==301000,d
    l=await client_loyalty(a,r['client']['id'])
    for cid,amt in ((3442750,100000),(3442751,1000)):
        c=[c for c in l['certificates'] if c['id']==cid][0]; assert c['balance']==amt
        await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':cid},'amount':amt,'number':c.get('number')}})
    print('due after certs',await due(a,doc))
    await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':200000}})
    r=await a._raw_record(R)
    await a._request('PUT',f'/record/{L}/{R}',json=body(r,[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],1))
    l=await client_loyalty(a,r['client']['id'])
    print('att',(await a._raw_record(R))['attendance'],'left',await due(a,doc),'certs',[(c['id'],c['balance']) for c in l['certificates'] if c['balance']])
asyncio.run(main())
