# case.py ID [NAME]: report text and Altegio state of a bot case (matches by name on the case day when no appointment).
import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_checkout import due
db=sqlite3.connect('data/bot.sqlite3')
cid=int(sys.argv[1]); c=dict(zip([d[0] for d in db.execute('select * from auto_cases limit 0').description],db.execute('select * from auto_cases where id=?',(cid,)).fetchone()))
print(c['source_key'],c['state']); print(c['next_text'])
async def show(a,L,x):
    r=await a._raw_record(x)
    print('REC',x,r['datetime'][11:16],r['client'].get('name') if r.get('client') else None,'att',r['attendance'],r['staff']['name'],[(s['title'],s['cost']) for s in r['services']],repr(r.get('comment')))
    for d in r['documents']:
        if d['type_id']==7:
            s=await a._sale(d['id']);print('  due',due(s),'items',[(i['title'],i['cost_to_pay_total']) for i in s['state']['items']],'pays',[(p['amount'],p.get('account_id')) for p in s['state']['payment_transactions']],'loy',[(t['type_id'],t['amount']) for t in s['state']['loyalty_transactions']])
    if not r.get('client'): return
    l=await client_loyalty(a,r['client']['id'])
    for m in l['abonements']:print('  AB',m['id'],m['type']['title'],m.get('balance_string'),'n',m.get('united_balance_services_count'))
    for k in l['certificates']:print('  CERT',k['id'],k['balance'],(k.get('type') or {}).get('title'))
    f=(await a._request('GET',f'/records/{L}',params={'client_id':r['client']['id'],'start_date':'2026-12-17','end_date':'2027-12-31'}))['data']
    print('  future',[(y['id'],y['datetime'][:16],y['staff']['name'],[s['title'] for s in y['services']],y.get('comment')) for y in f if not y.get('deleted')])
async def m():
    L=c['location'];a=Altegio(location_id=L)
    if c['appointment']: await show(a,L,c['appointment'])
    if len(sys.argv)>2:
        r=(await a._request('GET',f'/records/{L}',params={'start_date':c['day'],'end_date':c['day'],'count':300}))['data']
        for x in r:
            if sys.argv[2].lower() in ((x.get('client') or {}).get('name') or '').lower() and not x.get('deleted'): await show(a,L,x['id'])
asyncio.run(m())
