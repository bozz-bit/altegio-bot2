import asyncio,sys,aiohttp
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio,BASE
async def main():
    for loc in (1364297,1304220):
        a=Altegio(location_id=loc)
        async with aiohttp.ClientSession(headers=a.headers) as s:
            for p in (f"/company/{loc}", f"/records/{loc}?count=1"):
                async with s.get(BASE+p) as r: print(loc,p,r.status,(await r.text())[:200])
asyncio.run(main())
