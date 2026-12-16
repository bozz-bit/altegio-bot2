# Owner 13.12: «Все ... у мастера и без отчета ставь не пришел» — 12.12, unwatched branches.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import date
from altegio import Altegio
LOCS=[1188295,1270080,1313023,1313025,1349845,1095098,1344725,1285968,1285969]
SKIP={687973985,687950160,688165683,687346053,677460524,688061291,688075900,687563787}
async def main():
    go='go' in sys.argv; n=0
    for loc in LOCS:
        a=Altegio(location_id=loc)
        for x in await a.list_appointments(date(2026,12,12)):
            if x.attendance not in (0,2) or x.id in SKIP: continue
            r=await a._raw_record(x.id)
            if not r['services'] and 'обед' in (x.client_name or '').lower(): continue
            n+=1; print(loc,x.id,f'{x.dt:%H:%M}',x.client_name,'att',x.attendance,[s['title'] for s in r['services']])
            if not go: continue
            body={'staff_id':r['staff_id'],'services':[{'id':s['id'],'cost':s['cost'],'first_cost':s['first_cost'],'discount':s['discount']} for s in r['services']],
                  'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':-1,
                  'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
            try: await a._request('PUT',f'/record/{loc}/{x.id}',json=body)
            except Exception as e: print('   ERR',str(e)[:100])
            print('   ->',(await a._raw_record(x.id))['attendance'])
    print('total',n)
asyncio.run(main())
