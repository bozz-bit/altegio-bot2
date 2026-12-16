import asyncio,sys,sqlite3,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import datetime
from altegio import Altegio
APPLY='--apply' in sys.argv
c=sqlite3.connect('data/bot.sqlite3')
CASES=[int(x) for x in sys.argv[1:] if x.isdigit()] or [408,419,428,429,440,455,474,516,473]
async def one(cid):
    loc,appt,name=c.execute("select location,appointment,(select '' ) from auto_cases where id=?",(cid,)).fetchone()
    nid=None
    for s,b in c.execute("select step,body from execution_results where location=? and appointment=?",(loc,appt)):
        j=json.loads(b)
        if 'next_appointment_id' in j: nid=j['next_appointment_id']
    a=Altegio(location_id=loc)
    cur=await a.get_appointment(appt)
    raw=(await a._request("GET",f"/locations/{loc}/appointments/{nid}"))['data']
    rec=a._appointment(raw)
    members=await a.team_members()
    if not a.is_waiting_list(members.get(rec.team_member_id,'')):
        print(cid,nid,'уже не в листе ожидания:',members.get(rec.team_member_id),rec.starts_at); return
    masters=await a.working_masters(rec.dt.date())
    svc=[]
    for s in rec.services:
        lg=(await a._request("GET",f"/services/{loc}/{s['id']}"))['data']
        svc.append({int(x['id']):int(x['seance_length']) for x in lg['staff']})
    linked=[k for k in masters if all(k in st for st in svc)]
    order=sorted(linked,key=lambda k:(k!=cur.team_member_id,k))
    free={}
    for k in order:
        rows=(await a._request("GET",f"/timetable/seances/{loc}/{k}/{rec.dt:%Y-%m-%d}"))['data']
        slots={r['time']:r['is_free'] for r in rows}
        dur=raw.get('seance_length') or 0
        from datetime import timedelta
        free[k]=all(slots.get((rec.dt+timedelta(seconds=o)).strftime('%H:%M')) is True for o in range(0,dur,300))
    pick=next((k for k in order if free[k]),order[0] if order else None)
    print(cid,nid,rec.client_name,rec.starts_at,[s['name'] for s in rec.services],'мастер визита:',members.get(cur.team_member_id),'| в расписании:',{members[k]:free.get(k) for k in masters},'→',members.get(pick),'(свободно)' if pick and free[pick] else '(поверх занятого)')
    if not APPLY or not pick: return
    body={"staff_id":pick,"services":[{"id":s["id"],"cost":s["price"],"first_cost":s["price"],"discount":0} for s in rec.services],
          "client":{"id":rec.client_id},"datetime":rec.dt.isoformat(),"seance_length":raw.get("seance_length"),
          "comment":raw.get("comment") or "","attendance":raw.get("attendance",0),"save_if_busy":True,
          "send_sms":False,"sms_remain_hours":0,"email_remain_hours":0}
    if raw.get("technical_break_duration") is not None: body["technical_break_duration"]=raw["technical_break_duration"]
    try:
        await a._request("PUT",f"/record/{loc}/{nid}",json=body)
    except Exception as e:
        print('   ОШИБКА',e)
    raw2=(await a._request("GET",f"/locations/{loc}/appointments/{nid}"))['data']
    r2=a._appointment(raw2)
    print('   проверка:',members.get(r2.team_member_id),r2.starts_at,[s['name'] for s in r2.services],'comment=',repr(raw2.get('comment')),'att=',raw2.get('attendance'))
async def main():
    for cid in CASES:
        try: await one(cid)
        except Exception as e: print(cid,'ошибка',e)
asyncio.run(main())
