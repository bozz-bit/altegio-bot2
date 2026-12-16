# Owner 14.12 «да»: Шодиёна (Акай) 13.12 доделка — add «+ предоплата» at 0 to the empty record.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_addons import ensure_addons
async def main():
    a=Altegio(location_id=1350406); ap=await a.get_appointment(688274554)
    ap=await ensure_addons(a,ap,Store('data/bot.sqlite3'),[{'name':'+ предоплата от 100000 сум или покупка абонемента','price':0}])
    print([(s['name'],s['price']) for s in ap.services])
asyncio.run(main())
