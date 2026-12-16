# addsvc.py LOC RID 'TITLE' AMT ACC [go]: add a paid service (e.g. shaving) to an already closed visit and pay it from ACC.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
LOC,RID,TITLE,AMT,ACC=int(sys.argv[1]),int(sys.argv[2]),sys.argv[3],int(sys.argv[4]),int(sys.argv[5]); GO='go' in sys.argv
async def main():
    a=Altegio(location_id=LOC); r=await a._raw_record(RID)
    sv=[s for s in (await a._request('GET',f'/services/{LOC}'))['data'] if s['title'].strip()==TITLE and s.get('active',1)]; assert len(sv)==1,sv
    doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    print('services',[(x['title'],x['cost']) for x in r['services']],'att',r['attendance'],'accounts',[(m['account']['id'],m['account']['title']) for m in s['payment_methods'] if m.get('slug')=='account'])
    assert all(x['id']!=sv[0]['id'] for x in r['services'])
    if not GO: return
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']]+[{'id':sv[0]['id'],'cost':AMT,'first_cost':AMT,'discount':0}],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':r['attendance'],
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    s=await a._sale(doc); d=[m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]; print('due',d); assert d==AMT
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':AMT}})
    r=await a._raw_record(RID); s=await a._sale(doc)
    print('services',[(x['title'],x['cost']) for x in r['services']],'att',r['attendance'],'due',[m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0])
asyncio.run(main())
