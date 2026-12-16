import asyncio,sys;sys.path.insert(0,'.')
from dotenv import load_dotenv;load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
async def one(loc):
  a=Altegio(location_id=loc)
  recs=(await a._request('GET',f'/records/{loc}',params={'start_date':'2026-12-14','end_date':'2026-12-14','count':300}))['data']
  print('=====',loc)
  for r in sorted(recs,key=lambda x:x['datetime']):
    cl=r.get('client') or {}
    if r.get('deleted') or r['attendance'] not in (0,2) or not cl.get('id'): continue
    print(r['datetime'][11:16],r['id'],cl.get('name'),'|',(r.get('staff') or {}).get('name'),'att',r['attendance'],[(s['title'],s['cost']) for s in r['services']],repr(r.get('comment'))[:70])
    for t in range(3):
      try:
        l=await client_loyalty(a,cl['id']); break
      except Exception: await asyncio.sleep(3)
    else: print('   (loyalty failed)'); continue
    for x in l['abonements']: print('   AB',x['id'],x['type']['title'],'left',x.get('united_balance_services_count'))
    for x in l['certificates']:
      if x['balance']: print('   CERT',x['id'],x['type']['title'],x['balance'])
async def main():
  for loc in map(int,sys.argv[1:]): await one(loc)
asyncio.run(main())
