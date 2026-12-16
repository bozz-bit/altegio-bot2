# Count master-column visits of given days that are not closed (attendance not 1 and not -1), all branches.
import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from locations import short_title
db=sqlite3.connect('data/bot.sqlite3')
locs=sorted({r[0] for r in db.execute('select location from watch_groups where enabled=1')}|{1188295,1270080,1349845,1095098,1344725,1285968,1285969,1313023,1313025})
async def one(loc,day):
    a=Altegio(location_id=loc)
    try: r=(await a._request('GET',f'/records/{loc}',params={'start_date':day,'end_date':day,'count':300}))['data']
    except Exception as e: return loc,day,[('ERR',str(e)[:60])]
    out=[(x['id'],x['datetime'][11:16],(x.get('client') or {}).get('name'),(x.get('staff') or {}).get('name'),x.get('attendance'))
         for x in r if x.get('client') and not x.get('deleted') and x.get('attendance') not in (1,-1) and 'ожидани' not in ((x.get('staff') or {}).get('name') or '').lower()]
    return loc,day,out
async def main():
    res=await asyncio.gather(*[one(l,d) for d in sys.argv[1:] for l in locs])
    for d in sys.argv[1:]:
        tot=0
        for loc,day,out in res:
            if day!=d or not out: continue
            tot+=len(out); print(d,loc,(short_title(loc) if loc in __import__('locations').LOCATIONS else loc),len(out),[(o[1],o[2],o[4]) for o in out])
        print('TOTAL',d,tot)
asyncio.run(main())
