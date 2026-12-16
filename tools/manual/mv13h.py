# Хусния (Kristall): client asked for 13:00 with Шахзода; the bot booked 14:00 from the report.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
LOC,SRC,DAY,NEW='1304220',687929177,'2027-01-10','2027-01-10T13:00:00+05:00'
async def main():
    a=Altegio(location_id=int(LOC)); src=await a._raw_record(SRC); cid=src['client']['id']
    recs=[r for r in (await a._request('GET',f'/records/{LOC}',params={'client_id':cid,'start_date':DAY,'end_date':DAY}))['data'] if not r.get('deleted')]
    print([(r['id'],r['datetime'],r['staff_id'],(r.get('staff') or {}).get('name')) for r in recs],'src staff',src['staff_id'],(src.get('staff') or {}).get('name'))
    if len(recs)!=1 or 'go' not in sys.argv: return
    r=recs[0]
    body={'staff_id':r['staff_id'],'services':[{'id':s['id'],'cost':s['cost'],'first_cost':s['first_cost'],'discount':s.get('discount',0)} for s in r['services']],
          'client':{'id':cid},'datetime':NEW,'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':0,'save_if_busy':True,'send_sms':False}
    await a._request('PUT',f'/record/{LOC}/{r["id"]}',json=body)
    v=await a._raw_record(r['id']); print('->',v['datetime'],v['staff_id'],(v.get('staff') or {}).get('name'),repr(v.get('comment')))
asyncio.run(main())
