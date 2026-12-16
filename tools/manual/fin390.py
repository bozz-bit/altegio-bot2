import asyncio,sys
from datetime import datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from financial_context import item_debt
from visit_checkout import due
LOC,APPT,DOC,OLD,OLD_ITEM,MID=1302760,687230318,785217386,764488755,641087103,5714984
async def main():
    a=Altegio(location_id=LOC);P=f'/locations/{LOC}/sale/'
    s=await a._sale(DOC); assert due(s)==1805000 and not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    await a._request('POST',P+f'{DOC}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':MID},'number':'343405'}})
    s=await a._sale(DOC); print('after redeem due',due(s)); assert due(s)==1200000
    await a._request('POST',P+f'{DOC}/payment',json={'payment':{'method':{'slug':'account','account_id':2639784},'amount':1200000}})
    s=await a._sale(DOC); print('after cash due',due(s),[(t['amount'],t['sale_item_id']) for t in s['state']['payment_transactions']]); assert due(s)==0
    old=await a._sale(OLD); assert item_debt(old,OLD_ITEM)[0]==2756200
    for cid,num,amt in ((3487209,'989708',500000),(3487210,'033550',700000)):
        await a._request('POST',P+f'{OLD}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':cid},'amount':amt,'number':num}})
    old=await a._sale(OLD); debt=item_debt(old,OLD_ITEM)[0]; print('old debt',debt)
    m=[m for m in (await client_loyalty(a,(await a._raw_record(APPT))['client']['id']))['abonements'] if m['id']==MID][0]
    bal=m.get('united_balance',m.get('united_balance_services_count')); print('balance',bal)
    await a._request('POST',f'/locations/{LOC}/appointments/{APPT}/attendance',json={'attendance':1})
    raw=await a._raw_record(APPT); print('att',raw['attendance'])
    DT=datetime(2027,1,19,19,0); cur=a._appointment(raw)
    ex=[x for x in await a.list_appointments(DT.date()) if x.client_id==cur.client_id and x.attendance!=-1]
    if ex: print('next exists',[(x.id,x.dt) for x in ex]); return
    z=cur.services[0]
    body={'staff_id':raw['staff_id'],'services':[{'id':z['id'],'cost':z['price'],'first_cost':z['price'],'discount':0}],'client':{'id':cur.client_id},
      'datetime':DT.isoformat(),'seance_length':raw['seance_length'],'comment':f'ост {bal}/9 долг {debt}','attendance':0,'save_if_busy':False,
      'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0,'api_id':f'lalaser-next-{LOC}-{APPT}'}
    from altegio import AltegioError
    try: r=(await a._request('POST',f'/locations/{LOC}/appointments',json=body))['data']
    except AltegioError as e:
        if '409' not in str(e): raise
        print('409 -> confirm'); body['save_if_busy']=True; r=(await a._request('POST',f'/locations/{LOC}/appointments',json=body))['data']
    r=r if isinstance(r,list) else [r]; v=await a._raw_record(r[0]['id'])
    print('next',v['id'],v['datetime'],[x['title'] for x in v['services']],repr(v['comment']),v['staff_id'])
asyncio.run(main())
