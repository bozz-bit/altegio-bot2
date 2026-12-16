import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from locations import short_title
db=sqlite3.connect('data/bot.sqlite3')
locs=[r[0] for r in db.execute('select location from watch_groups where enabled=1 and location not in (select location from ignored_locations)')]
async def one(loc):
    a=Altegio(location_id=loc)
    try: r=(await a._request('GET',f'/records/{loc}',params={'start_date':'2026-12-09','end_date':'2026-12-09','count':300}))['data']
    except Exception as e: return loc,[('ERR',str(e))]
    out=[]
    for x in sorted(r,key=lambda x:x['datetime']):
        if x.get('deleted') or x.get('attendance') in (1,-1) or not x['services']: continue
        out.append((x['id'],x['datetime'][11:16],(x.get('client') or {}).get('name'),x.get('attendance'),[s['title'] for s in x['services']]))
    return loc,out
async def main():
    for loc,out in await asyncio.gather(*[one(l) for l in locs]):
        print('==',loc,short_title(loc),len(out))
        for o in out:
            case=db.execute('select id,state from auto_cases where appointment=?',(o[0],)).fetchone() if o[0]!='ERR' else None
            print('  ',o,case)
asyncio.run(main())
