import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
c=sqlite3.connect('data/bot.sqlite3')
rows=c.execute("select id,location,appointment from auto_cases where day='2026-12-08' and state in ('needs_answer','waiting','blocked') and appointment is not null order by location,id").fetchall()
async def one(cid,loc,ap):
    a=Altegio(location_id=loc)
    try:
        raw=await a._raw_record(ap);appt=a._appointment(raw)
        s=f"#{cid} {appt.dt:%H:%M} {appt.client_name} att={appt.attendance} svc={[(x['name'],x['price']) for x in appt.services]} goods={len(raw.get('goods_transactions') or [])} comment={raw.get('comment')!r}"
        if appt.client_id:
            l=await client_loyalty(a,appt.client_id)
            s+=f"\n    ab={[(m['id'],(m.get('type') or {}).get('title'),m.get('united_balance',m.get('united_balance_services_count')),(m.get('status') or {}).get('slug')) for m in l['abonements']]} cert={[(x['id'],x['balance']) for x in l['certificates']]}"
        else: s+=' NO CLIENT'
        return s
    except Exception as e:return f'#{cid} ERR {e}'
async def main():
    for r in rows:
        print(await one(*r))
asyncio.run(main())
