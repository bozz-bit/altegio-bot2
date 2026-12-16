import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import date
from altegio import Altegio
LOCS={1188295:'Айбек',1270080:'Самарканд 1',1313023:'Минор',1313025:'Самарканд 3',1349845:'Сергели',1095098:'Фуркат',1344725:'Чиланзар',1285968:'Мирзо Улугбек',1285969:'Самарканд 2'}
async def main():
    for loc,n in LOCS.items():
        a=Altegio(location_id=loc)
        aps=await a.list_appointments(date(2026,12,12))
        print('==',n,loc,'всего',len(aps))
        for x in aps:
            if x.attendance==1 and not x.id==687563787: continue
            raw=await a._raw_record(x.id)
            print(f'  {x.dt:%H:%M} {x.id} {x.client_name} att{x.attendance} pf{raw.get("paid_full")} {[s["title"] for s in raw["services"]]} {repr((raw.get("comment") or "")[:60])}')
asyncio.run(main())
