import asyncio,sys
from datetime import datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
LOC,APPT=1350399,686046679
DT=datetime(2026,12,29,15,30)
async def main():
    a=Altegio(location_id=LOC)
    raw=await a._raw_record(APPT); cur=a._appointment(raw)
    if raw['attendance']!=1:
        await a._request('POST',f'/locations/{LOC}/appointments/{APPT}/attendance',json={'attendance':1})
    print('attendance',(await a._raw_record(APPT))['attendance'])
    existing=[x for x in await a.list_appointments(DT.date()) if x.client_id==cur.client_id and x.attendance!=-1]
    if existing: print('already has record',[(x.id,x.dt) for x in existing]); return
    staff=cur.team_member_id
    free=await a.is_master_free(staff,'Зона L',DT)
    print('master',staff,'free',free)
    if not free: print('master busy; stop'); return
    zona=[s for s in cur.services if s['name']=='Зона L'][0]
    body={"staff_id":staff,"services":[{"id":zona['id'],"cost":332000,"first_cost":332000,"discount":0}],"client":{"id":cur.client_id},
          "datetime":DT.isoformat(),"seance_length":raw['seance_length'],"comment":"ост 4/5 долг 894000","attendance":0,"save_if_busy":False,
          "send_sms":False,"sms_remain_hours":0,"email_remain_hours":0,"api_id":f"lalaser-next-{LOC}-{APPT}"}
    r=(await a._request('POST',f'/locations/{LOC}/appointments',json=body))['data']
    r=r if isinstance(r,list) else [r]; nid=r[0]['id']
    v=await a._raw_record(nid); print('next',nid,v['datetime'],[s['title'] for s in v['services']],v['comment'],v['staff_id'])
asyncio.run(main())
