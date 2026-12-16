# Owner rule 14.12 «такие не уточняй а сразу меняй»: Мадина (Сити Асель) 12.12 paid 371 000 for 3 zones = catalog promo at 371 000.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
async def main():
    a=Altegio(location_id=1357306); ap=await a.get_appointment(688161180)
    print(ap.services)
    r=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=ap.services[0]['id'],expected_price=250000,
        service_id=11855859,price=371000,approval='Owner rule 14.12.2026 catalog match: Мадина 12.12, 371 000 = Акция Подмышки + Бикини + Голени')
    print(r.services)
asyncio.run(main())
