import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from financial_context import financial_context
db=sqlite3.connect('data/bot.sqlite3')
rows=db.execute("select id,location,appointment from auto_cases where day='2026-12-13' and state!='done' and appointment is not null and id in (760,761)").fetchall()
async def main():
    for cid,loc,ap in sorted(rows,key=lambda x:(x[1],x[0])):
        a=Altegio(location_id=loc)
        try:
            raw=await a._raw_record(ap)
            l=await client_loyalty(a,raw['client']['id'])
            for m in l['abonements']:
                fc=await financial_context(a,raw,m['id'],None,None)
                print(cid,loc,ap,raw['client']['name'],'AB',m['id'],m['type']['title'],'left',m.get('united_balance_services_count',m.get('united_balance')),'debt',fc['debt'],'doc',fc.get('purchase_document'))
        except Exception as e: print(cid,'ERR',repr(e)[:150])
        await asyncio.sleep(0.5)
asyncio.run(main())
