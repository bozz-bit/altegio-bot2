import asyncio,sys,copy
from datetime import datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio,AltegioError
from loyalty_data import client_loyalty
from financial_context import item_debt
from visit_checkout import due,bridge_products
from visit_goods import read,product_line,save_attendance
LOC=1302760;CASH,BANK=2639784,2639785
a=Altegio(location_id=LOC);P=f'/locations/{LOC}/sale/'
async def pay(doc,method,amount=None,number=None):
    body={'method':method}
    if amount: body['amount']=amount
    if number: body['number']=number
    await a._request('POST',P+f'{doc}/payment',json={'payment':body})
    s=await a._sale(doc);return due(s)
async def attend_next(ap,dt,comment):
    await a._request('POST',f'/locations/{LOC}/appointments/{ap}/attendance',json={'attendance':1})
    raw=await a._raw_record(ap);print('  att',raw['attendance'])
    if not dt: return
    cur=a._appointment(raw)
    ex=[x for x in await a.list_appointments(dt.date()) if x.client_id==cur.client_id and x.attendance!=-1]
    if ex: print('  next exists',[(x.id,x.dt) for x in ex]);return
    z=cur.services[0]
    body={'staff_id':raw['staff_id'],'services':[{'id':z['id'],'cost':z['price'],'first_cost':z['price'],'discount':0}],'client':{'id':cur.client_id},
      'datetime':dt.isoformat(),'seance_length':raw['seance_length'],'comment':comment,'attendance':0,'save_if_busy':False,
      'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0,'api_id':f'lalaser-next-{LOC}-{ap}'}
    try: r=(await a._request('POST',f'/locations/{LOC}/appointments',json=body))['data']
    except AltegioError as e:
        if '409' not in str(e): raise
        print('  409 -> confirm');body['save_if_busy']=True;r=(await a._request('POST',f'/locations/{LOC}/appointments',json=body))['data']
    r=r if isinstance(r,list) else [r];v=await a._raw_record(r[0]['id'])
    print('  next',v['id'],v['datetime'],[x['title'] for x in v['services']],repr(v['comment']),v['staff_id'])
async def shahlo():
    print('Шахло');doc=772418251;assert due(await a._sale(doc))==332000
    print('  due',await pay(doc,{'slug':'loyalty_certificate','loyalty_certificate_id':3405575},100000,'445038'))
    print('  due',await pay(doc,{'slug':'loyalty_certificate','loyalty_certificate_id':3405576},2000,'833249'))
    d=await pay(doc,{'slug':'account','account_id':CASH},230000);print('  due',d);assert d==0
    await attend_next(675867322,None,None)
async def gulhumor():
    print('Гулхумор');doc=784314181;ap=686432208;assert due(await a._sale(doc))==332000
    print('  due',await pay(doc,{'slug':'loyalty_certificate','loyalty_certificate_id':3440861},300000,'733820'))
    d=await pay(doc,{'slug':'account','account_id':BANK},32000);print('  due',d);assert d==0
    appt=await a.get_appointment(ap);ps=await bridge_products(a,332000,appt.team_member_id);print('  certs',[p['amount'] for p in ps])
    rec=copy.deepcopy(await read(a,appt));lines=[]
    for p in ps:
        code=(await a._request('GET',f'/loyalty/generate_code/{LOC}/{p["product"]}'))['data']['code'];lines.append(product_line(p,p['amount'],code))
    rec['attendance_good_items']=lines;await save_attendance(a,rec,'attendance_good_items')
    s=await a._sale(doc);print('  due after certs',due(s));assert due(s)==332000
    d=await pay(doc,{'slug':'account','account_id':BANK},332000);print('  due',d);assert d==0
    l=await client_loyalty(a,appt.client_id);print('  certs now',[(c['id'],c['balance']) for c in l['certificates'] if c['balance']])
    await attend_next(ap,datetime(2027,1,7,9,0),'пред 332000')
async def mohi():
    print('Мохичехра');doc=776487863;ap=679487740;assert due(await a._sale(doc))==605000
    d=await pay(doc,{'slug':'loyalty_abonement','loyalty_abonement_id':5648700},None,'897011');print('  due',d);assert d==0
    raw=await a._raw_record(ap);l=await client_loyalty(a,raw['client']['id']);m=[m for m in l['abonements'] if m['id']==5648700]
    bal=m[0].get('united_balance',m[0].get('united_balance_services_count')) if m else 0
    tx=(await a._request('GET',f'/storage_operations/goods_transactions/{LOC}/{m[0]["goods_transaction_id"]}'))['data'] if m else None
    debt=item_debt(await a._sale(tx['document_id']),m[0]['goods_transaction_id'])[0] if m else 0
    print('  bal',bal,'debt',debt)
    await attend_next(ap,datetime(2027,2,8,16,0),f'ост {bal}/9'+(f' долг {debt}' if debt else ''))
async def main():
    for f in sys.argv[1:]: await globals()[f]()
asyncio.run(main())
