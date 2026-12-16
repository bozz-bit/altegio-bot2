import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from financial_context import financial_context
async def main():
    for loc in map(int,sys.argv[1:]):
        a=Altegio(location_id=loc)
        r=(await a._request('GET',f'/records/{loc}',params={'start_date':'2026-12-13','end_date':'2026-12-13','count':300}))['data']
        print('==',loc)
        for x in sorted(r,key=lambda x:x['datetime']):
            st=(x.get('staff') or {}).get('name') or ''
            if x.get('deleted') or 'ожидани' in st.lower(): continue
            cl=x.get('client') or {}
            print(f"  {x['datetime'][11:16]} {x['id']} {cl.get('name')} {st} att{x['attendance']} {[(s['title'],s['cost']) for s in x['services']]}")
            if x['attendance']==1 or not cl.get('id'): continue
            for t in range(3):
                try:
                    raw=await a._raw_record(x['id']); l=await client_loyalty(a,cl['id'])
                    for m in l['abonements']:
                        try: d=(await financial_context(a,raw,m['id'],None,None))['debt']
                        except Exception as e: d='?'+str(e)[:40]
                        print('     AB',m['id'],m['type']['title'],'left',m.get('united_balance_services_count'),'debt',d)
                    for c in l['certificates']:
                        if c['balance']: print('     CERT',c['id'],c['balance'])
                    break
                except Exception as e: await asyncio.sleep(3)
asyncio.run(main())
