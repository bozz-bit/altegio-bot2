# Durdonabonu (Навои) 14.12: master's record (Эльнора) is empty; the waiting-list duplicate carries Комплекс 6. Put the service on the master's record.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
LOC,RID,SRC=1328749,687953784,683791254
async def main():
    a=Altegio(location_id=LOC); r=await a._raw_record(RID); src=await a._raw_record(SRC)
    assert not r['services'] and len(src['services'])==1
    sv=src['services'][0]
    body={'staff_id':r['staff_id'],'services':[{'id':sv['id'],'cost':sv['cost'],'first_cost':sv['first_cost'],'discount':0}],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':max(r['seance_length'],src['seance_length']),'comment':src.get('comment') or '','attendance':2,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    ap=await a.get_appointment(RID); print(ap.attendance,[(s['name'],s['price']) for s in ap.services])
asyncio.run(main())
