import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
async def main():
    a=Altegio(location_id=int(sys.argv[1]))
    raw=await a._raw_record(int(sys.argv[2]));cid=raw['client']['id']
    print('client',cid,raw['client'].get('name'))
    for st in (None,['redeemed'],['expired'],['frozen']):
        try:
            l=await client_loyalty(a,cid,**({'abonement_statuses':st} if st else {}))
            print(st,'ab',[(m['id'],m.get('number'),m.get('status'),m.get('united_balance')) for m in l['abonements']],'cert',[(c['id'],c['balance']) for c in l['certificates']])
        except Exception as e:print(st,'ERR',e)
asyncio.run(main())
