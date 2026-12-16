import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import due
db=sqlite3.connect('data/bot.sqlite3')
async def main():
    for cid in map(int,sys.argv[1:]):
        loc,ap,st=db.execute('select location,appointment,state from auto_cases where id=?',(cid,)).fetchone()
        if not ap: print(cid,st,loc,'no appointment');continue
        a=Altegio(location_id=loc); raw=await a._raw_record(ap)
        docs=[d for d in raw.get('documents',[]) if d.get('type_id')==7]
        d=None; pays=None
        if docs:
            s=await a._sale(docs[0]['id']); d=due(s); pays=len(s['state']['payment_transactions'])+len(s['state']['loyalty_transactions'])
        print(cid,st,loc,ap,raw['client'].get('name') if raw.get('client') else None,'att',raw['attendance'],'due',d,'pays',pays,[ (x['title'],x['cost']) for x in raw['services']])
asyncio.run(main())
