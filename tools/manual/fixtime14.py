# Owner 14.12: next date without time -> current visit's time (or report time). Move auto-picked 09:00 bookings.
import asyncio,sys,sqlite3,re
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import datetime
from altegio import Altegio
EXPLICIT={913:'10:00',915:'11:00',917:'13:00',854:'12:00'}
async def main():
    db=sqlite3.connect('data/bot.sqlite3')
    for cid,loc,ap,res in db.execute("select id,location,appointment,result from auto_cases where day='2026-12-14' and state='done' and result like '%подобрано автоматически%'"):
        if cid==838 or cid==883: continue
        m=re.search(r'Следующая запись (\d\d)\.(\d\d)\.(\d{4}) (\d\d:\d\d)',res); d=datetime(int(m[3]),int(m[2]),int(m[1])).date()
        a=Altegio(location_id=loc); src=await a._raw_record(ap); want=EXPLICIT.get(cid) or src['datetime'][11:16]
        recs=[z for z in await a.list_appointments(d) if z.client_id==src['client']['id'] and z.attendance!=-1]
        if len(recs)!=1: print('SKIP',cid,len(recs)); continue
        r=await a._raw_record(recs[0].id)
        if r['datetime'][11:16]==want: print('ok',cid,want); continue
        body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
              'client':{'id':r['client']['id']},'datetime':f'{d}T{want}:00+05:00','seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':0,
              'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
        await a._request('PUT',f'/record/{loc}/{r["id"]}',json=body)
        v=await a._raw_record(r['id']); print(cid,loc,(src.get('client') or {}).get('name'),r['datetime'][5:16],'->',v['datetime'][5:16],v['staff']['name'])
asyncio.run(main())
