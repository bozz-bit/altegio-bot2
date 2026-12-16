import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_checkout import due
LOC=int(sys.argv[1])
async def main():
    a=Altegio(location_id=LOC)
    for ap in map(int,sys.argv[2:]):
        raw=await a._raw_record(ap);docs=[d['id'] for d in raw['documents'] if d.get('type_id')==7]
        s=await a._sale(docs[0]);print(ap,raw['client']['name'],'doc',docs[0],'due',due(s),'att',raw['attendance'],[(i['id'],i['title'],i['cost_to_pay_total']) for i in s['state']['items']],'paid',s['state']['payment_transactions'],s['state']['loyalty_transactions'])
        print('  methods',[(p.get('slug'),p.get('account_id') or p.get('loyalty_certificate_id') or p.get('loyalty_abonement_id'),(p.get('account') or {}).get('title'),p.get('applicable_amount'),p.get('is_applicable')) for p in s['payment_methods'] if p.get('is_applicable')])
        l=await client_loyalty(a,raw['client']['id'])
        print('  certs',[(c['id'],c['number'],c['balance']) for c in l['certificates'] if c['balance']],'abs',[(m['id'],m['type']['title'],m.get('united_balance',m.get('united_balance_services_count')),m.get('number')) for m in l['abonements']])
asyncio.run(main())
