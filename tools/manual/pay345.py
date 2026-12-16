import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from financial_context import item_debt
from visit_checkout import due
LOC,DOC,CERT_ITEM,CASH,OLD,OLD_ITEM,CARD,NUM=1350399,783880491,657936552,2739249,783901095,656525373,3486984,'413758'
async def main():
    a=Altegio(location_id=LOC)
    s=await a._sale(DOC); assert due(s)==300000 and not s['state']['payment_transactions'], 'state changed'
    await a._request('POST',f'/locations/{LOC}/sale/{DOC}/payment',json={'payment':{'method':{'slug':'account','account_id':CASH},'amount':300000}})
    s2=await a._sale(DOC); new=[t for t in s2['state']['payment_transactions']]
    print('cash paid',[(t['amount'],t['sale_item_id'],t['account_id']) for t in new],'due',due(s2))
    assert due(s2)==0 and len(new)==1 and new[0]['sale_item_id']==CERT_ITEM, 'cash payment not confirmed'
    old=await a._sale(OLD); d=item_debt(old,OLD_ITEM)[0]; assert d==1194000, d
    await a._request('POST',f'/locations/{LOC}/sale/{OLD}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':CARD},'amount':300000,'number':NUM}})
    old2=await a._sale(OLD); print('old debt after',item_debt(old2,OLD_ITEM)[0])
asyncio.run(main())
