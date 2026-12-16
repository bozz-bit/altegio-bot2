# Мадина (Самарканд 1): report says next 04.01 15:00; bot booked 09:00 with another master. Move to her master Мастона, 15:00.
import asyncio,sys
from datetime import datetime,timedelta
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio,AltegioError
LOC,REC,REF='1270080',688403839,687151542
async def main():
    a=Altegio(location_id=int(LOC)); r=await a._raw_record(REC); ref=await a._raw_record(REF)
    staff=int(sys.argv[1]) if len(sys.argv)>1 and sys.argv[1].isdigit() else ref['staff_id']; new=datetime.fromisoformat('2027-01-04T15:00:00'); end=new+timedelta(seconds=r['seance_length'])
    sch=(await a._request('GET',f'/schedule/{LOC}/{staff}/2027-01-04/2027-01-04'))['data']
    day=(await a._request('GET',f'/records/{LOC}',params={'staff_id':staff,'start_date':'2027-01-04','end_date':'2027-01-04'}))['data']
    clash=[(x['id'],x['datetime'][11:16]) for x in day if not x.get('deleted') and x.get('attendance')!=-1
           and datetime.fromisoformat(x['datetime'][:19])<end and datetime.fromisoformat(x['datetime'][:19])+timedelta(seconds=x['seance_length'])>new]
    print(r['client']['name'],r['datetime'],r['staff_id'],'->',staff,'','sched',sch,'clash',clash)
    if 'go' in sys.argv:
        body={'staff_id':staff,'services':[{'id':s['id'],'cost':s['cost'],'first_cost':s['first_cost'],'discount':s.get('discount',0)} for s in r['services']],
              'client':{'id':r['client']['id']},'datetime':new.isoformat(),'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':0,
              'save_if_busy':True,'send_sms':False}
        await a._request('PUT',f'/record/{LOC}/{REC}',json=body)
        v=await a._raw_record(REC);print('moved ->',v['datetime'],v['staff_id'],[s['title'] for s in v['services']],repr(v.get('comment')))
asyncio.run(main())
