import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
async def main():
    a=Altegio(location_id=int(sys.argv[1]))
    raw=await a._raw_record(int(sys.argv[2]));cid=raw['client']['id']
    l=await client_loyalty(a,cid)
    for m in l['abonements']:
        t=m.get('type') or {}
        print(raw['client']['name'],m['id'],'type:',t.get('title'),'bal',m.get('united_balance'),'cost',m.get('cost') or t.get('cost'),'balances',json.dumps(m.get('balance_container') or {},ensure_ascii=False)[:300])
    print('cert',[(c['id'],c['balance'],(c.get('type') or {}).get('title')) for c in l['certificates']])
asyncio.run(main())
