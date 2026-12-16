import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
async def main():
    a=Altegio(location_id=1350399); ap=await a.get_appointment(684206481)
    print('было',ap.services)
    after=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=11855873,expected_price=605000,service_id=11855871,price=332000,
        approval='Owner approved in chat 12.12.2026: «Да, открывай» (Жулдыз, Зона L x3)')
    print('стало',after.services)
asyncio.run(main())
