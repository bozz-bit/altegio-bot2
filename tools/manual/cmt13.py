# Эльза: next comment must count the admin's 50k certificate too (300k + 50k).
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
LOC,SRC,DAY,NEW='1188295',688206479,'2027-02-20','пред 350000'
async def main():
    a=Altegio(location_id=int(LOC)); src=await a._raw_record(SRC); cid=src['client']['id']
    recs=[r for r in (await a._request('GET',f'/records/{LOC}',params={'client_id':cid,'start_date':DAY,'end_date':DAY}))['data'] if not r.get('deleted')]
    print([(r['id'],r['datetime'],r['staff_id'],repr(r.get('comment'))) for r in recs])
    if len(recs)!=1 or 'go' not in sys.argv: return
    r=recs[0]
    body={'staff_id':r['staff_id'],'services':[{'id':s['id'],'cost':s['cost'],'first_cost':s['first_cost'],'discount':s.get('discount',0)} for s in r['services']],
          'client':{'id':cid},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':NEW,'attendance':r['attendance'],
          'save_if_busy':True,'send_sms':False}
    await a._request('PUT',f'/record/{LOC}/{r["id"]}',json=body)
    v=await a._raw_record(r['id']); print('->',v['datetime'],v['staff_id'],[s['title'] for s in v['services']],repr(v.get('comment')))
asyncio.run(main())
