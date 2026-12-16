import asyncio,sys,re
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from membership_purchase import products_catalog
async def main():
    a=Altegio(location_id=int(sys.argv[1]))
    for p in await products_catalog(a):
        if re.search(sys.argv[2],f"{p.get('title')} {p.get('cost')}",re.I): print(p['good_id'],p.get('title'),p.get('cost'))
asyncio.run(main())
