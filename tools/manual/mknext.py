import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import date,datetime
from altegio import Altegio
SID=11855873
async def put(loc,src,staff,when,comment,move=None):
    a=Altegio(location_id=loc); y=await a.get_appointment(src)
    svc=(await a._request('GET',f'/services/{loc}/{SID}'))['data']
    staffmap={int(s['id']):int(s['seance_length']) for s in svc['staff']}
    assert svc['title'].endswith('Комплекс 1') and staff in staffmap,(svc['title'],staff)
    dt=datetime.fromisoformat(when+'+05:00')
    body={"staff_id":staff,"services":[{"id":SID,"cost":int(svc['price_min']),"first_cost":int(svc['price_min']),"discount":0}],"client":{"id":y.client_id},
          "datetime":dt.isoformat(),"seance_length":staffmap[staff],"comment":comment,"attendance":0,"save_if_busy":True,
          "send_sms":False,"sms_remain_hours":0,"email_remain_hours":0}
    if move:
        await a._request("PUT",f"/record/{loc}/{move}",json=body); rid=move
    else:
        ex=[z for z in await a.list_appointments(dt.date()) if z.client_id==y.client_id]; assert not ex,ex
        body["api_id"]=f"lalaser-next-{loc}-{src}"
        r=(await a._request("POST",f"/locations/{loc}/appointments",json=body))['data']; rid=int((r[0] if isinstance(r,list) else r)['id'])
    z=await a.get_appointment(rid); raw=await a._raw_record(rid)
    print(y.client_name,'→',rid,z.starts_at,z.team_member_id,[s['name'] for s in z.services],'att',z.attendance,'comment',raw.get('comment'))
async def main():
    await put(1270080,683210498,2810232,'2027-01-12T18:00:00','ост 4/5 долг 1582000')
    await put(1313025,680324734,3144777,'2027-01-04T10:00:00','пред 200000')
    await put(1313025,687976111,3144777,'2027-01-04T15:00:00','пред 300000',move=688101333)
asyncio.run(main())
