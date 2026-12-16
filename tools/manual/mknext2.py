import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import datetime
from altegio import Altegio
async def put(loc,src,title,when,comment,go):
    a=Altegio(location_id=loc); y=await a.get_appointment(src); raw0=await a._raw_record(src)
    staff=int(sys.argv[2]) if len(sys.argv)>2 else int(raw0['staff_id'])
    svcs=(await a._request('GET',f'/services/{loc}'))['data']
    svc=[s for s in svcs if s['title'].strip()==title and s.get('active',1)]
    assert len(svc)==1,[s['title'] for s in svc]; svc=(await a._request('GET',f"/services/{loc}/{svc[0]['id']}"))['data']
    staffmap={int(s['id']):int(s['seance_length']) for s in svc['staff']}
    dt=datetime.fromisoformat(when+'+05:00')
    sched=(await a._request('GET',f'/schedule/{loc}/{staff}/{dt.date()}/{dt.date()}'))['data']
    works=bool(sched and sched[0].get('is_working'))
    print(y.client_name,'staff',staff,raw0.get('staff',{}).get('name'),'works',works,'in svc',staff in staffmap,svc['title'],svc['price_min'])
    ex=[z for z in await a.list_appointments(dt.date()) if z.client_id==y.client_id]; print(' existing',[(z.id,z.starts_at) for z in ex])
    if not go or ex or not works or staff not in staffmap: return
    body={"staff_id":staff,"services":[{"id":svc['id'],"cost":int(svc['price_min']),"first_cost":int(svc['price_min']),"discount":0}],"client":{"id":y.client_id},
          "datetime":dt.isoformat(),"seance_length":staffmap[staff],"comment":comment,"attendance":0,"save_if_busy":True,
          "send_sms":False,"sms_remain_hours":0,"email_remain_hours":0,"api_id":f"lalaser-next-{loc}-{src}"}
    r=(await a._request("POST",f"/locations/{loc}/appointments",json=body))['data']; rid=int((r[0] if isinstance(r,list) else r)['id'])
    z=await a.get_appointment(rid); raw=await a._raw_record(rid)
    print(' →',rid,z.starts_at,z.team_member_id,[s['name'] for s in z.services],'att',z.attendance,'comment',raw.get('comment'))
async def main():
    go='go' in sys.argv
    #await put(1364297,683383732,'Комплекс 6','2027-01-07T13:00:00','',go)
    await put(1339453,680307477,'Комплекс 2','2027-02-07T15:00:00','ост 1/3',go)
if __name__=="__main__": asyncio.run(main())
