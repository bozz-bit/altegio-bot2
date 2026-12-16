# Owner 13.12 «Закрывай визиты за 13.12»: debt payment straight into the membership sale when visit certificates can't match the sum.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from financial_context import financial_context
async def main():
    loc,rid,amount,kind=int(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]),sys.argv[4]; go='go' in sys.argv
    a=Altegio(location_id=loc); raw=await a._raw_record(rid)
    l=await client_loyalty(a,raw['client']['id']); assert len(l['abonements'])==1
    f=await financial_context(a,raw,l['abonements'][0]['id'],None,None)
    doc=f['purchase_document']; s=await a._sale(doc)
    acc=[m for m in s['payment_methods'] if m.get('slug')=='account' and bool((m.get('account') or {}).get('is_cash'))==(kind=='cash') and m.get('is_applicable')]
    print(rid,raw['client']['name'],'debt',f['debt'],'doc',doc,'acc',[(m['account_id'],m['account'].get('title'),m.get('applicable_amount')) for m in acc])
    if not go: return
    assert len(acc)==1 and amount<=f['debt']
    await a._request('POST',f'/locations/{loc}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':acc[0]['account_id']},'amount':amount}})
    f=await financial_context(a,await a._raw_record(rid),l['abonements'][0]['id'],None,None); print('  -> debt',f['debt'])
asyncio.run(main())
