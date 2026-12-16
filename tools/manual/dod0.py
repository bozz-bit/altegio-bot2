# Owner 16.12 «Да, поставь»: touch-up bookings cost 0, comment «доделка».
import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
J=[(728,'2026-12-20'),(821,'2026-12-18')]
GO='go' in sys.argv
async def main():
    db=sqlite3.connect('data/bot.sqlite3')
    for cid,day in J:
        loc,src=db.execute('select location,appointment from auto_cases where id=?',(cid,)).fetchone()
        a=Altegio(location_id=loc); c=(await a._raw_record(src))['client']['id']
        res=await a._request('GET',f'/records/{loc}',params={'client_id':c,'start_date':day,'end_date':day})
        recs=res.get('data',[]); print(cid,loc,[(x['id'],x['datetime'],[(s['title'],s['cost']) for s in x['services']],x.get('comment')) for x in recs])
        if not GO or len(recs)!=1: continue
        r=recs[0]
        body={'staff_id':r['staff_id'],'services':[{'id':s['id'],'cost':0,'first_cost':0,'discount':0} for s in r['services']],
              'client':{'id':c},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':'доделка','attendance':r['attendance'],
              'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
        try: await a._request('PUT',f'/record/{loc}/{r["id"]}',json=body)
        except Exception as e: print(' PUT ERR',repr(e)[:150])
        x=await a._raw_record(r['id']); print(' ->',x['id'],x['datetime'],[(s['title'],s['cost']) for s in x['services']],x.get('comment'))
asyncio.run(main())
