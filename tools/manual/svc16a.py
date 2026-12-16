# 15.12 reports: record service differs, report matches catalog (rule promo-by-price).
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_service_correction import replace_single_service
J=[(1188295,688192067,1085000,13762321,500000,'Анастасия: акция всё тело 500 000 по отчёту (активная акция 7+ зон)')]
async def main():
    st=Store('data/bot.sqlite3')
    for L,R,old,sid,p,why in J:
        a=Altegio(location_id=L); ap=await a.get_appointment(R)
        try:
            r=await replace_single_service(a,ap,st,expected_id=ap.services[0]['id'],expected_price=old,service_id=sid,price=p,approval='Rule promo-by-price 15.12.2026: '+why)
            print(R,[(s.get('name'),s.get('cost')) for s in r.services])
        except Exception as e: print(R,'ERR',repr(e)[:200])
asyncio.run(main())
