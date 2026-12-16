import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import date
from altegio import Altegio
R=[(1350406,'2027-01-12'),(1350398,'2027-01-06'),(1339453,'2026-12-25'),(1339453,'2027-01-10'),(1304220,'2027-01-14'),(1302760,'2026-12-21'),(1350406,'2027-01-03'),(1309808,'2027-01-12')]
async def main():
    for loc,d in R:
        a=Altegio(location_id=loc)
        try: m=await a.working_masters(date.fromisoformat(d))
        except Exception as e: m=str(e)[:80]
        print(loc,d,m)
asyncio.run(main())
