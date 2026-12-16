import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    a=Altegio(location_id=1323705)
    s=(await a._request("GET","/services/1323705/12225983"))["data"]
    print({k:s.get(k) for k in ('id','title','active','is_multi','price_min','price_max')}, 'staff',len(s.get('staff',[])))
    raw=await a._raw_record(int(sys.argv[1])) if len(sys.argv)>1 else None
    if raw: print(raw.get('services'))
asyncio.run(main())
