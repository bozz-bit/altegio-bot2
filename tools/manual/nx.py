# nx.py LOC SRC 'TITLE' YYYY-MM-DDTHH:MM:SS 'COMMENT' [staff=N] [cost=N] [go]
import asyncio,sys
sys.path.insert(0,'.');sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
import mknext2
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import datetime
from altegio import Altegio
async def main():
    L,SRC,TITLE,WHEN,COMMENT=int(sys.argv[1]),int(sys.argv[2]),sys.argv[3],sys.argv[4],sys.argv[5]
    opt=dict(x.split('=') for x in sys.argv[6:] if '=' in x); go='go' in sys.argv
    a=Altegio(location_id=L); y=await a.get_appointment(SRC); raw0=await a._raw_record(SRC)
    staff=int(opt.get('staff',raw0['staff_id']))
    svcs=(await a._request('GET',f'/services/{L}'))['data']
    svc=[s for s in svcs if s['title'].strip()==TITLE and s.get('active',1)]
    assert len(svc)==1,[s['title'] for s in svc]; svc=(await a._request('GET',f"/services/{L}/{svc[0]['id']}"))['data']
    staffmap={int(s['id']):int(s['seance_length']) for s in svc['staff']}
    dt=datetime.fromisoformat(WHEN+'+05:00')
    sched=(await a._request('GET',f'/schedule/{L}/{staff}/{dt.date()}/{dt.date()}'))['data']
    works=bool(sched and sched[0].get('is_working'))
    cost=int(opt.get('cost',svc['price_min']))
    print(y.client_name,'staff',staff,'works',works,'in svc',staff in staffmap,svc['title'],cost)
    ex=[z for z in await a.list_appointments(dt.date()) if z.client_id==y.client_id]; print(' existing',[(z.id,z.starts_at) for z in ex])
    if not go or ex or staff not in staffmap or (not works and 'force' not in sys.argv): return
    body={"staff_id":staff,"services":[{"id":svc['id'],"cost":cost,"first_cost":cost,"discount":0}],"client":{"id":y.client_id},
          "datetime":dt.isoformat(),"seance_length":staffmap[staff],"comment":COMMENT,"attendance":0,"save_if_busy":True,
          "send_sms":False,"sms_remain_hours":0,"email_remain_hours":0,"api_id":f"lalaser-next-{L}-{SRC}"}
    r=(await a._request("POST",f"/locations/{L}/appointments",json=body))['data']; rid=int((r[0] if isinstance(r,list) else r)['id'])
    z=await a.get_appointment(rid); raw=await a._raw_record(rid)
    print(' ->',rid,z.starts_at,z.team_member_id,[(s['name'],s.get('cost')) for s in z.services],'comment',raw.get('comment'))
asyncio.run(main())
