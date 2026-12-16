import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    for loc in map(int,sys.argv[2:]):
        a=Altegio(location_id=loc)
        r=(await a._request('GET',f'/records/{loc}',params={'start_date':sys.argv[1],'end_date':sys.argv[1],'count':300}))['data']
        print('==',loc,len(r))
        for x in sorted(r,key=lambda x:x['datetime']):
            if x.get('deleted'): continue
            cl=x.get('client') or {}
            print(f"  {x['datetime'][11:16]} {x['id']} {cl.get('name')} {(x.get('staff') or {}).get('name')} att{x['attendance']} pf{x.get('paid_full')} {[(s['title'],s['cost']) for s in x['services']]} {repr((x.get('comment') or '')[:50])}")
asyncio.run(main())
