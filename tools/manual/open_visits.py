import asyncio,sys,sqlite3,datetime,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from locations import LOCATION_IDS, short_title
from locations import LOCATIONS as NAMES
db=sqlite3.connect('data/bot.sqlite3')
days=[datetime.date(2026,12,d) for d in map(int,sys.argv[1:])]
async def loc_scan(loc):
    a=Altegio(location_id=loc); out=[]
    for d in days:
        try: masters=await a.working_masters(d); rows=await a.list_appointments(d)
        except Exception as e: out.append((loc,d,'ERR',str(e)[:80])); continue
        for z in rows:
            if z.deleted or z.attendance in (1,-1): continue
            if (z.team_member_name or '').strip()=='Лист ожидания': continue
            case=db.execute('select id,state from auto_cases where location=? and appointment=?',(loc,z.id)).fetchone()
            out.append((loc,d,z.dt.strftime('%H:%M'),z.client_name,z.team_member_name,z.attendance,[s['name'] for s in z.services],case,'works' if (not masters or z.team_member_id in masters) else 'OFF'))
    return out
async def main():
    locs=[l for l, in db.execute("select distinct location from auto_cases where day>='2026-12-08'")]
    res=await asyncio.gather(*(loc_scan(l) for l in locs))
    for r in res:
        for x in r:
            print(NAMES.get(x[0],x[0]),'|',*x[1:],sep=' ')
asyncio.run(main())
