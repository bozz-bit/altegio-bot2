# Маржона (Бухара 2) 12.12: record had Комплекс 6, the visit is her Комплекс 2 x3 membership session.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
async def main():
    a=Altegio(location_id=1357307); ap=await a.get_appointment(683014883)
    print(ap.services)
    r=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=ap.services[0]['id'],expected_price=1085000,
        service_id=11855874,price=702000,approval='Owner rule 14.12.2026 catalog match: Маржона 12.12, session of her Комплекс 2 x3 membership')
    print(r.services)
asyncio.run(main())
