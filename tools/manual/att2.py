# Reset attendance 1 -> 2 on unpaid records (no payments in the sale) so the closing flow can run.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def main():
    LOC=int(sys.argv[1])
    a=Altegio(location_id=LOC)
    for RID in map(int,sys.argv[2:]):
        r=await a._raw_record(RID); doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
        assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and r['attendance']==1
        body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
              'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':2,
              'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
        await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
        print(RID,(await a._raw_record(RID))['attendance'])
asyncio.run(main())
