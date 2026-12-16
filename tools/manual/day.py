import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    loc=int(sys.argv[1]);a=Altegio(location_id=loc)
    recs=(await a._request('GET',f'/records/{loc}',params={'start_date':sys.argv[2],'end_date':sys.argv[2],'count':200}))['data']
    for r in recs:
        if r.get('deleted'):continue
        print(r['id'],r['datetime'][11:16],(r.get('client') or {}).get('name'),r.get('attendance'),[s['title'][:40] for s in r['services']])
asyncio.run(main())
