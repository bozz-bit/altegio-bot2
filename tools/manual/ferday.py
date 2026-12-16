import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
LOC=1302760
async def main():
    a=Altegio(location_id=LOC)
    r=(await a._request('GET',f'/records/{LOC}',params={'start_date':'2026-12-09','end_date':'2026-12-09','count':300}))['data']
    for x in sorted(r,key=lambda x:x['datetime']):
        if x.get('deleted'):continue
        cl=x.get('client') or {}
        print('REC',x['id'],x['datetime'][11:16],cl.get('name'),'att',x.get('attendance'),[(s['title'],s['cost']) for s in x['services']],repr(x.get('comment'))[:60],'staff',x['staff_id'])
        if not cl.get('id'):continue
        l=await client_loyalty(a,cl['id'])
        for m in l['abonements']: print('   AB',m['id'],m['type']['title'],'bal',m.get('united_balance',m.get('united_balance_services_count')),'united',m.get('is_united_balance'))
        for c in l['certificates']:
            if c['balance']: print('   CERT',c['id'],(c.get('type') or {}).get('title'),c['balance'])
asyncio.run(main())
