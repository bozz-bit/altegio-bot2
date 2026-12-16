# abopen.py LOC RID 'TYPE TITLE' TOTAL [go]: owner 16.12 «да» Мафтуна (Чиланзар): sell membership inside the visit, redeem the first session,
# pay the membership with ALL valid certificates (several cards), leave the rest as debt, mark «пришла».
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from membership_purchase import catalog,products_catalog,certificate_valid
from loyalty_data import client_loyalty
from visit_goods import product_line, read, save_attendance
async def due(a,doc):
    s=await a._sale(doc); return s
async def main():
    L,R=int(sys.argv[1]),int(sys.argv[2]);TITLE,TOTAL=sys.argv[3],int(sys.argv[4]);GO=sys.argv[-1]=='go'
    a=Altegio(location_id=L);ap=await a.get_appointment(R);raw=await a._raw_record(R)
    kinds=[k for k in await catalog(a) if k['title']==TITLE and k.get('united_balance_services_count')==TOTAL and not k.get('is_archived')]
    assert len(kinds)==1,[k['title'] for k in kinds];k=kinds[0];price=int(float(k['cost']))
    goods=[g for g in await products_catalog(a) if str(g.get('loyalty_abonement_type_id'))==str(k['id']) and not g.get('deleted') and not g.get('is_archived') and int(float(g.get('cost') or 0))==price]
    assert len(goods)==1,goods;g=goods[0]
    loy=await client_loyalty(a,ap.client_id);assert not loy['abonements'],'has membership'
    cards=[c for c in loy['certificates'] if certificate_valid(c)];cert=sum(int(float(c['balance'])) for c in cards)
    st=[s for s in (await a._request('GET',f'/storages/{L}'))['data'] if s.get('for_sale')==1];assert len(st)==1
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    print('type',k['id'],price,'good',g['good_id'],'cards',[(c['id'],c['balance']) for c in cards],'cert',cert,'debt',price-cert,'doc',doc)
    assert cert*3>=price
    if not GO:return
    s0=await a._sale(doc);assert not s0['state']['payment_transactions'] and not s0['state']['loyalty_transactions']
    code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{g["good_id"]}'))['data']['code'])
    p={'product':g['good_id'],'unit':g['unit_id'],'storage':st[0]['id'],'staff':raw['staff_id']}
    rec=copy.deepcopy(await read(a,ap,keep_goods=True))
    rec['attendance_good_items']=rec['attendance_good_items']+[product_line(p,price,code)]
    await save_attendance(a,rec,'attendance_good_items')
    loy=await client_loyalty(a,ap.client_id);ms=[m for m in loy['abonements'] if str(m.get('number'))==code];assert len(ms)==1,'membership not issued';mid=ms[0]['id']
    s=await a._sale(doc);item=[i for i in s['state']['items'] if i.get('good_id')==g['good_id']];assert len(item)==1;item=item[0]['id']
    opt=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('loyalty_abonement_id')==mid and m.get('is_applicable')]
    assert len(opt)==1,'membership does not cover the service'
    pay={'method':{'slug':'loyalty_abonement','loyalty_abonement_id':mid}}
    if opt[0]['loyalty_abonement'].get('number'):pay['number']=str(opt[0]['loyalty_abonement']['number'])
    await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':pay})
    for c in cards:
        await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':c['id']},'amount':int(float(c['balance'])),'number':str(c.get('number') or '')}})
    r=await a._raw_record(R)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'amount':x.get('amount',1),'cost':x['cost'],'first_cost':x['first_cost'],'discount':x.get('discount',0)} for x in r['services']],'client':{'id':r['client']['id']},'datetime':r['datetime'],
          'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{L}/{R}',json=body)
    s=await a._sale(doc);loy=await client_loyalty(a,ap.client_id)
    print('att',(await a._raw_record(R))['attendance'],'loy',len(s['state']['loyalty_transactions']),'AB',[(m['id'],m.get('united_balance')) for m in loy['abonements']],'certs',[(c['id'],c['balance']) for c in loy['certificates'] if certificate_valid(c)])
    print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']])
asyncio.run(main())
