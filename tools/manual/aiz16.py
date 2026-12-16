# Owner 16.12 «Да, закрывай» Айзада (Мирзо): promo «+ предоплата» 371 000 (50 000 paid to admins without certificate = visit debt)
# + membership Комплекс 2 х5 (+1 gift) 3 088 800 opened without a session; transfer 3 409 800 in the visit.
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from membership_purchase import catalog,products_catalog
from loyalty_data import client_loyalty
from visit_goods import product_line, read, save_attendance
L,R,DOC,ACC,TITLE,PAY=1285968,688444488,786588906,2604944,'Комплекс 2 х5 3088800',3409800
async def main():
    a=Altegio(location_id=L);ap=await a.get_appointment(R);raw=await a._raw_record(R)
    k=[k for k in await catalog(a) if k['title']==TITLE];assert len(k)==1;k=k[0];price=int(float(k['cost']))
    g=[g for g in await products_catalog(a) if str(g.get('loyalty_abonement_type_id'))==str(k['id']) and not g.get('deleted') and not g.get('is_archived') and int(float(g.get('cost') or 0))==price];assert len(g)==1;g=g[0]
    st=[s for s in (await a._request('GET',f'/storages/{L}'))['data'] if s.get('for_sale')==1];assert len(st)==1
    s=await a._sale(DOC);assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and len(s['state']['items'])==2
    assert not (await client_loyalty(a,ap.client_id))['abonements']
    code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{g["good_id"]}'))['data']['code'])
    p={'product':g['good_id'],'unit':g['unit_id'],'storage':st[0]['id'],'staff':raw['staff_id']}
    rec=copy.deepcopy(await read(a,ap,keep_goods=True));rec['attendance_good_items']=rec['attendance_good_items']+[product_line(p,price,code)]
    await save_attendance(a,rec,'attendance_good_items')
    ms=[m for m in (await client_loyalty(a,ap.client_id))['abonements'] if str(m.get('number'))==code];assert len(ms)==1,'membership not issued';mid=ms[0]['id']
    await a._request('POST',f'/chains/{k["salon_group_id"]}/loyalty/memberships/{mid}/set_balance',json={'united_balance_services_count':6})
    await a._request('POST',f'/locations/{L}/sale/{DOC}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':PAY}})
    r=await a._raw_record(R)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'amount':x.get('amount',1),'cost':x['cost'],'first_cost':x['first_cost'],'discount':x.get('discount',0)} for x in r['services']],'client':{'id':r['client']['id']},'datetime':r['datetime'],
          'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{L}/{R}',json=body)
    s=await a._sale(DOC);m=[m for m in (await client_loyalty(a,ap.client_id))['abonements'] if m['id']==mid][0]
    print('att',(await a._raw_record(R))['attendance'],'AB',mid,m.get('united_balance'),'pays',[(t.get('amount'),t.get('sale_item_id')) for t in s['state']['payment_transactions']])
    print('items',[(i['id'],i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']])
asyncio.run(main())
