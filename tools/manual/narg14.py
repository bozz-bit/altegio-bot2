# Owner 14.12 «Да»: Наргиза (Фуркат) 14.12 — whitening membership has 0 left; only «пришла», no redemption/payment.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
LOC,RID=1095098,686492668
async def main():
    a=Altegio(location_id=LOC); r=await a._raw_record(RID); assert r['attendance'] in (0,2)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    print('att',(await a._raw_record(RID))['attendance'])
asyncio.run(main())
