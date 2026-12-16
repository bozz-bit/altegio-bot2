import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_price import correct_service_price
JOBS=[(335,250000,200000),(332,250000,200000),(316,250000,200000),(319,250000,200000),(321,250000,200000),(311,250000,200000),(330,650000,600000)]
async def main():
    store=Store('data/bot.sqlite3')
    for cid,old,new in JOBS:
        loc,ap=store.db.execute('select location,appointment from auto_cases where id=?',(cid,)).fetchone()
        a=Altegio(location_id=loc)
        try:
            appt=await a.get_appointment(ap)
            await correct_service_price(a,appt,store,expected_price=old,price=new)
            after=await a.get_appointment(ap)
            print(cid,'OK',[(s['name'],s['price']) for s in after.services])
        except Exception as e:print(cid,'FAIL',type(e).__name__,e)
asyncio.run(main())
