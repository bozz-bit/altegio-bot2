import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    loc,ap=int(sys.argv[1]),int(sys.argv[2]);a=Altegio(location_id=loc)
    r=await a._raw_record(ap)
    keep={k:r.get(k) for k in ('id','datetime','seance_length','staff_id','attendance','comment','deleted','client')}
    keep['client']={'id':(r.get('client') or {}).get('id'),'name':(r.get('client') or {}).get('name')}
    keep['services']=[{k:s.get(k) for k in ('id','title','cost','first_cost','amount')} for s in r.get('services',[])]
    keep['resource_instance_ids']=r.get('resource_instance_ids')
    print(json.dumps(keep,ensure_ascii=False,indent=1))
asyncio.run(main())
