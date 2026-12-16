import asyncio,sys,copy
from datetime import datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio,AltegioError
from loyalty_data import client_loyalty
from visit_checkout import due
from visit_goods import read,product_line,save_attendance
LOC,AP,DOC,CASH=1309808,682295290,779636841,2654570
CERTS=[(3456674,'582891',200000),(3458880,'155273',200000),(3459672,'794300',150000),(3476392,'433305',100000)]
async def main():
    a=Altegio(location_id=LOC);P=f'/locations/{LOC}/sale/{DOC}/payment'
    appt=await a.get_appointment(AP);cid=appt.client_id
    s=await a._sale(DOC);assert due(s)==780000 and not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    assert not [m for m in (await client_loyalty(a,cid))['abonements']]
    code=(await a._request('GET',f'/loyalty/generate_code/{LOC}/24593493'))['data']['code']
    rec=copy.deepcopy(await read(a,appt))
    rec['attendance_good_items']=[product_line({'product':24593493,'unit':216760,'storage':2627281,'staff':appt.team_member_id},4477200,code)]
    await save_attendance(a,rec,'attendance_good_items')
    s=await a._sale(DOC);print('due after add',due(s));assert due(s)==780000+4477200
    ms=[m for m in (await client_loyalty(a,cid))['abonements']];print('memberships',[(m['id'],m['type']['title'],m.get('united_balance_services_count'),m.get('number')) for m in ms]);assert len(ms)==1
    m=ms[0]
    await a._request('POST',P,json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':m['id']},'number':str(m['number'])}})
    s=await a._sale(DOC);print('due after redeem',due(s));assert due(s)==4477200
    for cid_,num,amt in CERTS:
        await a._request('POST',P,json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':cid_},'amount':amt,'number':num}})
    s=await a._sale(DOC);print('due after certs',due(s));assert due(s)==4477200-650000
    await a._request('POST',P,json={'payment':{'method':{'slug':'account','account_id':CASH},'amount':346000}})
    s=await a._sale(DOC);debt=due(s);print('debt',debt);assert debt==4477200-996000
    bal=[x for x in (await client_loyalty(a,cid))['abonements'] if x['id']==m['id']][0].get('united_balance_services_count');print('balance',bal)
    await a._request('POST',f'/locations/{LOC}/appointments/{AP}/attendance',json={'attendance':1})
    raw=await a._raw_record(AP);print('att',raw['attendance'])
    DT=datetime(2027,1,13,15,0)
    ex=[x for x in await a.list_appointments(DT.date()) if x.client_id==cid and x.attendance!=-1]
    if ex: print('next exists',[(x.id,x.dt) for x in ex]);return
    z=[x for x in appt.services][0]
    body={'staff_id':raw['staff_id'],'services':[{'id':z['id'],'cost':z['price'],'first_cost':z['price'],'discount':0}],'client':{'id':cid},'datetime':DT.isoformat(),'seance_length':raw['seance_length'],'comment':f'ост {bal}/7 долг {debt}','attendance':0,'save_if_busy':False,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0,'api_id':f'lalaser-next-{LOC}-{AP}'}
    try: r=(await a._request('POST',f'/locations/{LOC}/appointments',json=body))['data']
    except AltegioError as e:
        if '409' not in str(e): raise
        print('409 -> confirm');body['save_if_busy']=True;r=(await a._request('POST',f'/locations/{LOC}/appointments',json=body))['data']
    r=r if isinstance(r,list) else [r];v=await a._raw_record(r[0]['id']);print('next',v['id'],v['datetime'],[x['title'] for x in v['services']],repr(v['comment']))
asyncio.run(main())
