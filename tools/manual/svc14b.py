# Барно (Самарканд 1) 14.12: report promo armpits+bikini 250 000, record had Комплекс 1.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
async def main():
    a=Altegio(location_id=1270080); ap=await a.get_appointment(688366473)
    print(ap.services)
    r=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=ap.services[0]['id'],expected_price=605000,
        service_id=11855862,price=250000,approval='Owner rule 14.12.2026 catalog match: Барно 14.12 «бик, под за 250 000»')
    print(r.services)
asyncio.run(main())
