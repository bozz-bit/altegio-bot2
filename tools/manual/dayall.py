# dayall.py LOC... : all 15.12 records (not waiting list) with docs, memberships and certificates
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_checkout import due
async def main():
  for L in map(int,sys.argv[1:]):
    a=Altegio(location_id=L); print('#####',L)
    r=(await a._request('GET',f'/records/{L}',params={'start_date':'2026-12-15','end_date':'2026-12-15','count':300}))['data']
    for x in sorted(r,key=lambda x:x['datetime']):
        cl=x.get('client') or {}
        if x.get('deleted') or not cl.get('id') or 'ожидан' in (x.get('staff') or {}).get('name',''): continue
        print('REC',x['id'],x['datetime'][11:16],cl.get('name'),'att',x.get('attendance'),x['staff']['name'],[(s['title'],s['cost']) for s in x['services']],repr(x.get('comment'))[:90])
        raw=await a._raw_record(x['id']);docs=[d['id'] for d in raw.get('documents',[]) if d.get('type_id')==7]
        if docs:
            s=await a._sale(docs[0]);print('   doc due',due(s),'paid',[(t['amount'],t.get('account_id')) for t in s['state']['payment_transactions']],len(s['state']['loyalty_transactions']))
        l=await client_loyalty(a,cl['id'])
        for m in l['abonements']: print('   AB',m['id'],m['type']['title'],'bal',m.get('united_balance_services_count'))
        for c in l['certificates']:
            if c['balance']: print('   CERT',c['id'],(c.get('type') or {}).get('title'),c['balance'])
asyncio.run(main())
