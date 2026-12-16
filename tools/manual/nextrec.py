import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
db=sqlite3.connect('data/bot.sqlite3')
async def main():
    for cid in map(int,sys.argv[1:]):
        loc,ap=db.execute('select location,appointment from auto_cases where id=?',(cid,)).fetchone()
        a=Altegio(location_id=loc); raw=await a._raw_record(ap); cl=raw['client']['id']
        recs=(await a._request('GET',f'/records/{loc}',params={'client_id':cl,'start_date':'2026-12-09','end_date':'2027-03-01'}))['data']
        print(cid,raw['client']['name'],'att',raw['attendance'],'| next:',[(r['datetime'][:16],[s['title'] for s in r['services']],r.get('attendance'),(r.get('comment') or '')[:40]) for r in recs if not r.get('deleted')])
asyncio.run(main())
