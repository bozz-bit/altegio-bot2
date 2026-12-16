# Owner approved 14.12 «Да, открывай» for Зилола's new Комплекс 1 х9: the visit is that membership's session.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
async def main():
    a=Altegio(location_id=1188295); ap=await a.get_appointment(688206479)
    print(ap.services)
    s=(await a._request("GET","/services/1188295/13762323"))["data"]
    print(s.get('id'),s.get('title'),s.get('active'),s.get('price_min'))
    if 'go' in sys.argv:
        r=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=ap.services[0]['id'],expected_price=250000,
            service_id=13762323,price=371000,approval='Owner 14.12.2026: «есть же акция за 371 000» — Эльза 13.12, Четыре зоны вместо Подмышки + Бикини')
        print(r.services)
asyncio.run(main())
