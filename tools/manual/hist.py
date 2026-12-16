import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    loc=int(sys.argv[1]);a=Altegio(location_id=loc)
    raw=await a._raw_record(int(sys.argv[2]));cid=raw['client']['id']
    r=(await a._request('GET',f'/records/{loc}',params={'client_id':cid,'count':50}))['data']
    for x in sorted(r,key=lambda x:x['datetime']):
        print(x['id'],x['datetime'][:16],'att',x.get('attendance'),'paid',x.get('paid_full'),[(s['title'],s.get('cost')) for s in x['services']],(x.get('comment') or '')[:80])
asyncio.run(main())
