import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
L,R=int(sys.argv[1]),int(sys.argv[2])
async def main():
    a=Altegio(location_id=L); ap=await a.get_appointment(R); r=await a._raw_record(R)
    print('att',r['attendance'],'pf',r.get('paid_full'),'client',ap.client_id)
    for d in r['documents']:
        if d.get('type_id')==7:
            s=await a._sale(d['id']); print('visit doc',d['id'],'pay',[(t.get('amount'),(t.get('account') or {}).get('title')) for t in s['state']['payment_transactions']],'loy',[(t.get('amount'),t.get('type_id'),t.get('loyalty_certificate_id'),t.get('loyalty_abonement_id')) for t in s['state']['loyalty_transactions']])
    l=await client_loyalty(a,ap.client_id)
    for m in l['abonements']: print('AB',m['id'],m.get('number'),(m.get('type') or {}).get('title') if isinstance(m.get('type'),dict) else m.get('title'),'bal',m.get('united_balance',m.get('united_balance_services_count')),'debt' ,m.get('debt'))
    for c in l['certificates']: print('CERT',c['id'],c.get('number'),'bal',c.get('balance'),(c.get('type') or {}).get('title') if isinstance(c.get('type'),dict) else '')
asyncio.run(main())
