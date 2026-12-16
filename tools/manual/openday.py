import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from locations import short_title
DAY=sys.argv[1]
db=sqlite3.connect('data/bot.sqlite3')
locs=sorted({r[0] for r in db.execute('select location from watch_groups where enabled=1 and location not in (select location from ignored_locations)')})
async def one(loc):
    a=Altegio(location_id=loc)
    try: r=(await a._request('GET',f'/records/{loc}',params={'start_date':DAY,'end_date':DAY,'count':300}))['data']
    except Exception as e: return loc,[('ERR',str(e)[:80])],0
    out=[]
    for x in sorted(r,key=lambda x:x['datetime']):
        if x.get('deleted') or x.get('attendance')==-1: continue
        unpaid=x.get('paid_full')!=1 and sum(s.get('cost',0) for s in x['services'])>0
        if x.get('attendance')==1 and not unpaid and x['services']: continue
        out.append((x['id'],x['datetime'][11:16],(x.get('client') or {}).get('name'),'att',x.get('attendance'),'paid_full',x.get('paid_full'),[(s['title'],s.get('cost')) for s in x['services']]))
    return loc,out,len(r)
async def main():
    for loc,out,n in await asyncio.gather(*[one(l) for l in locs]):
        print('==',loc,short_title(loc),'всего',n,'открыто',len(out))
        for o in out:
            case=db.execute('select id,state from auto_cases where appointment=?',(o[0],)).fetchone() if o[0]!='ERR' else None
            print('  ',o,case)
asyncio.run(main())
