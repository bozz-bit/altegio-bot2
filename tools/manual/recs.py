import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_checkout import due
# args: LOC:RID ...
async def one(LOC,RID):
    a=Altegio(location_id=LOC)
    x=await a._raw_record(RID)
    cl=x.get('client') or {}
    print('REC',LOC,RID,x['datetime'][:16],cl.get('name'),'staff',x.get('staff_id'),(x.get('staff') or {}).get('name'),'att',x.get('attendance'),'del',x.get('deleted'),[(s['id'],s['title'],s['cost'],s.get('first_cost')) for s in x['services']],repr(x.get('comment'))[:80])
    docs=[d['id'] for d in x.get('documents',[]) if d.get('type_id')==7]
    if docs:
        s=await a._sale(docs[0]);print('   doc',docs[0],'due',due(s),'paid',[(t['amount'],t.get('account_id')) for t in s['state']['payment_transactions']],'loy',len(s['state']['loyalty_transactions']),'goods',[(g.get('title'),g.get('cost')) for g in s['state'].get('goods_transactions',[])])
    if cl.get('id'):
        l=await client_loyalty(a,cl['id'])
        for m in l['abonements']: print('   AB',m['id'],m['type']['title'],'bal',m.get('balance_string'),m.get('united_balance_services_count'),'status',(m.get('status') or {}).get('title') if isinstance(m.get('status'),dict) else m.get('status'))
        for c in l['certificates']:
            if c['balance']: print('   CERT',c['id'],(c.get('type') or {}).get('title'),c['balance'])
async def main():
    for arg in sys.argv[1:]:
        L,R=arg.split(':')
        try: await one(int(L),int(R))
        except Exception as e: print('ERR',arg,repr(e)[:200])
asyncio.run(main())
