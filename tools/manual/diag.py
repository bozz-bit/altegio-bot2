import asyncio,sys
from datetime import date
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    a=Altegio(location_id=int(sys.argv[1]))
    d=date(2026,12,8)
    ms,apps=await asyncio.gather(a.working_masters(d),a.list_appointments(d))
    print('masters',ms)
    for x in apps:
        if sys.argv[2] in x.client_name.casefold():
            print(x.id,x.dt,repr(x.client_name),'att',x.attendance,'tm',x.team_member_id,x.service_title,'del',x.deleted)
asyncio.run(main())
