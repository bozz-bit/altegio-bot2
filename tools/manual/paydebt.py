# Owner 13.12: «Всё наличными» — Mirzo Ulugbek debts paid cash into the membership purchase sale.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from financial_context import financial_context
async def one(loc,rid,mid,amount,go):
    a=Altegio(location_id=loc); raw=await a._raw_record(rid)
    f=await financial_context(a,raw,mid,None,None)
    doc=f['purchase_document']; s=await a._sale(doc)
    cash=[m for m in s['payment_methods'] if m.get('slug')=='account' and (m.get('account') or {}).get('is_cash') and m.get('is_applicable')]
    print(rid,raw['client']['name'],'debt',f['debt'],'doc',doc,'cash',[(m['account_id'],m['account'].get('title'),m.get('applicable_amount')) for m in cash])
    if not go: return
    assert f['debt']==amount and len(cash)==1
    await a._request('POST',f'/locations/{loc}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':cash[0]['account_id']},'amount':amount}})
    f=await financial_context(a,await a._raw_record(rid),mid,None,None); print('  -> debt',f['debt'])
async def main():
    go='go' in sys.argv
    pass
    await one(1285968,683850364,5655305,414200,go)
asyncio.run(main())
