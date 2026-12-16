import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
LOC,RID=1350406,688274554
async def main():
    a=Altegio(location_id=LOC); r=await a._raw_record(RID)
    assert not r['services'], r['services']
    body={'staff_id':r['staff_id'],'services':[{'id':11855866,'cost':0,'first_cost':0,'discount':0}],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':r['attendance'],
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    ap=await a.get_appointment(RID); print(ap.attendance,[(s['name'],s['price']) for s in ap.services])
asyncio.run(main())
