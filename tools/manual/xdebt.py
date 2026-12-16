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
    await one(1188295,768321353,647498814,2406440,888800)
    await one(1349845,767285777,644058276,2738102,434700)
asyncio.run(main())
