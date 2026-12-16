# Дилрабо (Навои) 14.12: report Зона L 332 000, record Комплекс 1.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
async def main():
    a=Altegio(location_id=1328749); ap=await a.get_appointment(682281543)
    print(ap.services)
    r=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=ap.services[0]['id'],expected_price=605000,
        service_id=11855871,price=332000,approval='Owner rule 14.12.2026 catalog match: Дилрабо 14.12 report «зона L 332000», record had Комплекс 1')
    print(r.services)
asyncio.run(main())
