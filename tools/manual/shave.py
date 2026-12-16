# shave.py LOC RID ABID ACC AMT: membership session + paid shaving add-on. Add «Бритье» at AMT, redeem session first, then pay AMT.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
LOC,RID,ABID,ACC,AMT=map(int,sys.argv[1:6])
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=LOC); r=await a._raw_record(RID)
    sv=[s for s in (await a._request('GET',f'/services/{LOC}'))['data'] if s['title'].strip().lower() in ('бритье','бритьё') and s.get('active',1)]; assert len(sv)==1,sv
    sid=sv[0]['id']; assert len(r['services'])==1
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']]+[{'id':sid,'cost':AMT,'first_cost':AMT,'discount':0}],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':r['attendance'],
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    r=await a._raw_record(RID); doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    print('services',[(x['title'],x['cost']) for x in r['services']]); assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]; assert len(ab)==1 and ab[0]['loyalty_abonement_id']==ABID
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ABID},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    d=await due(a,doc); print('due after redeem',d); assert d==AMT
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':AMT}})
    r=await a._raw_record(RID); body['attendance']=1; body['services']=[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']]
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    l=await client_loyalty(a,r['client']['id'])
    print('due',await due(a,doc),'att',(await a._raw_record(RID))['attendance'],'AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']])
asyncio.run(main())
