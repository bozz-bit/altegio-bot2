import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
async def main():
    a=Altegio(location_id=1188295); ap=await a.get_appointment(686925612)
    s=ap.services[0]; print('было',ap.services)
    after=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=s['id'],expected_price=s['price'],service_id=s['id'],price=500000,
        approval='Report 11.12: promo all body 500 000 (report price wins)')
    print('стало',after.services)
asyncio.run(main())
