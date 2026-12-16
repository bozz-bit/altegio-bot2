import asyncio,sys;sys.path.insert(0,'.')
from dotenv import load_dotenv;load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
LOC=int(sys.argv[1]); DAY=sys.argv[2]; NAMES=[n.lower() for n in sys.argv[3:]]
async def m():
  a=Altegio(location_id=LOC)
  recs=(await a._request('GET',f'/records/{LOC}',params={'start_date':DAY,'end_date':DAY,'count':300}))['data']
  for r in sorted(recs,key=lambda x:x['datetime']):
    cl=r.get('client') or {}
    if r.get('deleted') or not any(n in (cl.get('name') or '').lower() for n in NAMES): continue
    print(r['datetime'][11:16],r['id'],cl.get('name'),'staff',(r.get('staff') or {}).get('name'),'att',r['attendance'],[(s['title'],s['cost']) for s in r['services']],repr(r.get('comment'))[:90])
    if cl.get('id'):
      l=await client_loyalty(a,cl['id'])
      for x in l['abonements']: print('   AB',x['id'],x['type']['title'],'left',x.get('united_balance_services_count'))
      for x in l['certificates']: print('   CERT',x['id'],x['type']['title'],x['balance'])
asyncio.run(m())
