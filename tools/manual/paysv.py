# paysv.py LOC RID ACC:AMT ... : pay the visit with accounts, then mark «пришла».
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    L,R=int(sys.argv[1]),int(sys.argv[2]); a=Altegio(location_id=L); r=await a._raw_record(R)
    doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]
    pays=[tuple(map(int,x.split(':'))) for x in sys.argv[3:]]
    d=await due(a,doc); print('due',d); assert d==sum(p[1] for p in pays),d
    for acc,amt in pays: await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':acc},'amount':amt}})
    r=await a._raw_record(R)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    try: await a._request('PUT',f'/record/{L}/{R}',json=body)
    except Exception as e: print('PUT ERR',repr(e)[:200])
    print('due',await due(a,doc),'att',(await a._raw_record(R))['attendance'])
asyncio.run(main())
