import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from financial_context import item_debt
from visit_checkout import due
LOC,APPT,DOC=1350399,686046679,783880491
async def main():
    a=Altegio(location_id=LOC);raw=await a._raw_record(APPT);cid=raw['client']['id']
    l=await client_loyalty(a,cid)
    for m in l['abonements']:
        print('AB',m['id'],m['type']['title'],'united',m.get('united_balance'),m.get('united_balance_services_count'),'gt',m.get('goods_transaction_id'))
        tx=(await a._request('GET',f'/storage_operations/goods_transactions/{LOC}/{m["goods_transaction_id"]}'))['data']
        print(' old doc',tx.get('document_id'))
        old=await a._sale(tx['document_id']);print(' old debt',item_debt(old,m['goods_transaction_id'])[0],'due',due(old))
        print(' old methods',[(p.get('slug'),p.get('loyalty_certificate_id'),p.get('applicable_amount'),p.get('is_applicable')) for p in old['payment_methods'] if p.get('slug')=='loyalty_certificate'])
    print('CERT',[(c['id'],c['balance'],c.get('number')) for c in l['certificates']])
    s=await a._sale(DOC)
    print('cur due',due(s),'methods',[(p.get('slug'),p.get('account_id'),(p.get('account') or {}).get('title'),(p.get('account') or {}).get('is_cash'),p.get('applicable_amount'),p.get('is_applicable')) for p in s['payment_methods'] if p.get('slug')=='account'])
    print('att',raw['attendance'])
asyncio.run(main())
