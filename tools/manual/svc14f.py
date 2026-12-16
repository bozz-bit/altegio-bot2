# Фазилат (Мирзо) 14.12: Акция Три зоны at 200 000.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
async def main():
    a=Altegio(location_id=1285968); ap=await a.get_appointment(688505396)
    print(ap.services)
    r=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=ap.services[0]['id'],expected_price=250000,
        service_id=13762322,price=200000,approval='Owner 14.12.2026 «Да, проводи»: Фазилат — Акция Три зоны за 200 000')
    print(r.services)
asyncio.run(main())
