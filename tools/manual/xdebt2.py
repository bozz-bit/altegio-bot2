# Owner 14.12 «Да, проводи»: membership bought in another branch — pay its debt in the purchase document there.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from financial_context import item_debt
async def one(loc,doc,item,acc,amt):
    a=Altegio(location_id=loc); s=await a._sale(doc); d=item_debt(s,item)[0]; assert d==amt,(loc,d,amt)
    await a._request('POST',f'/locations/{loc}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':acc},'amount':amt}})
    s=await a._sale(doc); print(loc,doc,'debt after',item_debt(s,item)[0])
async def main():
    await one(1344725,748809727,650088889,2727383,1075400)
asyncio.run(main())
