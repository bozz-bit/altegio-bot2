import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
async def main():
    L=int(sys.argv[1]);a=Altegio(location_id=L)
    for amt in map(int,sys.argv[2:]):
        try: print(amt,[(c['amount'],c['type'],c['product']) for c in await bridge_products(a,amt,0)])
        except Exception as e: print(amt,'ERR',e)
asyncio.run(main())
