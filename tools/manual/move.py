import asyncio,sys,sqlite3
from datetime import datetime,timedelta
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
db=sqlite3.connect('data/bot.sqlite3')
# case: (wrong datetime, correct datetime)
JOBS0={296:('2026-12-29T09:00','2026-12-29T10:00'),297:('2027-06-05T09:00','2027-01-05T09:00'),
      326:('2027-01-13T09:00','2027-01-13T10:30'),327:('2027-01-13T10:00','2027-01-13T16:00'),349:('2026-12-29T09:00','2026-12-29T17:30')}
JOBS={k:v for k,v in JOBS0.items() if str(k) in sys.argv} or JOBS0
GO='go' in sys.argv
async def main():
    for cid,(wrong,right) in JOBS.items():
        loc,ap=db.execute('select location,appointment from auto_cases where id=?',(cid,)).fetchone()
        a=Altegio(location_id=loc);cur=await a._raw_record(ap);client=cur['client']['id']
        recs=(await a._request('GET',f'/records/{loc}',params={'client_id':client,'start_date':wrong[:10],'end_date':wrong[:10]}))['data']
        rec=[r for r in recs if r['datetime'][:16]==wrong and not r.get('deleted') and r.get('attendance')==0]
        if len(rec)!=1: print(cid,'record not found',[(r['id'],r['datetime']) for r in recs]);continue
        r=rec[0];new=datetime.fromisoformat(right);end=new+timedelta(seconds=r['seance_length'])
        day=(await a._request('GET',f'/records/{loc}',params={'staff_id':r['staff_id'],'start_date':right[:10],'end_date':right[:10]}))['data']
        clash=[(x['id'],x['datetime'][11:16],(x.get('client') or {}).get('name')) for x in day if x['id']!=r['id'] and not x.get('deleted') and x.get('attendance')!=-1
               and datetime.fromisoformat(x['datetime'][:19])<end and datetime.fromisoformat(x['datetime'][:19])+timedelta(seconds=x['seance_length'])>new]
        print(cid,r['client']['name'],r['id'],wrong,'->',right,'staff',r['staff_id'],'clash',clash)
        if GO and (not clash or 'force' in sys.argv):
            body={'staff_id':r['staff_id'],'services':[{'id':s['id'],'cost':s['cost'],'first_cost':s['first_cost'],'discount':s.get('discount',0)} for s in r['services']],
                  'client':{'id':client},'datetime':new.isoformat(),'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':0,
                  'save_if_busy':bool(clash),'send_sms':False}
            from altegio import AltegioError
            try: await a._request('PUT',f'/record/{loc}/{r["id"]}',json=body)
            except AltegioError as e:
                if '409' not in str(e): raise
                print('   409 -> confirm overlap'); body['save_if_busy']=True
                await a._request('PUT',f'/record/{loc}/{r["id"]}',json=body)
            v=await a._raw_record(r['id']);print('   moved ->',v['datetime'],v['staff_id'],[s['title'] for s in v['services']],repr(v.get('comment')))
asyncio.run(main())
