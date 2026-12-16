import asyncio,sys,re
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    loc=int(sys.argv[1]);a=Altegio(location_id=loc)
    svcs=await a._request('GET',f'/company/{loc}/services')
    for s in (svcs if isinstance(svcs,list) else svcs.get('data',[])):
        if re.search(sys.argv[2],s.get('title',''),re.I):print(s['id'],s['title'],s.get('price_min'),s.get('active'))
asyncio.run(main())
