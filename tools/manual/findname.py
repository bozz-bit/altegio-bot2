import asyncio,sys,sqlite3,re
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
pat=re.compile(sys.argv[1],re.I);day=sys.argv[2]
locs=sorted({r[0] for r in sqlite3.connect('data/bot.sqlite3').execute('select distinct location from auto_cases where location is not null')})
async def main():
    for L in locs:
        try:
            a=Altegio(location_id=L)
            r=(await a._request('GET',f'/records/{L}',params={'start_date':day,'end_date':day,'count':300}))['data']
        except Exception as e: print('ERR',L,repr(e)[:80]);continue
        for x in r:
            cl=x.get('client') or {}
            if pat.search(cl.get('name') or '') or pat.search(cl.get('surname') or ''):
                print(L,x['id'],x['datetime'][:16],cl.get('name'),cl.get('surname'),'del',x.get('deleted'),'att',x.get('attendance'),[(s['title'],s['cost']) for s in x['services']],(x.get('staff') or {}).get('name'))
asyncio.run(main())
