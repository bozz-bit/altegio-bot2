import asyncio,sys,sqlite3,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from locations import LOCATIONS
db=sqlite3.connect('data/bot.sqlite3')
UNW={1188295,1270080,1313023,1313025,1349845,1095098,1344725,1285968,1285969}
locs=sorted({r[0] for r in db.execute("select distinct location from auto_cases where day>='2026-12-10'")}-UNW)
used={r[0] for r in db.execute("select appointment from auto_cases where day='2026-12-13' and appointment is not null")}
CUT=sys.argv[1] if len(sys.argv)>1 else '16:00'
async def one(loc):
    a=Altegio(location_id=loc)
    for t in range(3):
        try: return loc,(await a._request('GET',f'/records/{loc}',params={'start_date':'2026-12-13','end_date':'2026-12-13','count':300}))['data']
        except Exception as e: await asyncio.sleep(3)
    return loc,None
async def main():
    for loc in locs:
        loc,r=await one(loc)
        if r is None: print('ERR',loc); continue
        for x in sorted(r,key=lambda x:x['datetime']):
            st=(x.get('staff') or {}).get('name') or ''
            if x.get('deleted') or 'ожидани' in st.lower() or x['attendance'] not in (0,2) or x['id'] in used: continue
            if x['datetime'][11:16]>=CUT: continue
            print(loc,LOCATIONS.get(loc),x['datetime'][11:16],x['id'],(x.get('client') or {}).get('name'),st,'att',x['attendance'],[s['title'] for s in x['services']])
        await asyncio.sleep(0.3)
asyncio.run(main())
