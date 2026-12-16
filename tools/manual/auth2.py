import asyncio,sys,aiohttp
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio,BASE
async def main():
    a=Altegio(location_id=1364297)
    async with aiohttp.ClientSession(headers=a.headers) as s:
        for u in (BASE+"/records/1364297?count=1", BASE+"/user/permissions/1364297", "https://api.alteg.io/api/v2/locations/1364297/appointments/687248248"):
            async with s.get(u) as r: print(u[-50:],r.status,(await r.text())[:150])
asyncio.run(main())
