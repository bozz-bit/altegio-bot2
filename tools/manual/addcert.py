# addcert.py LOC RID AMOUNT [go]: append certificate(s) of exact AMOUNT to the visit, print error body on failure.
import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import append, product_line, read
async def main():
    L,R,AMT=map(int,sys.argv[1:4]);a=Altegio(location_id=L);ap=await a.get_appointment(R);raw=await a._raw_record(R)
    ps=await bridge_products(a,AMT,raw['staff_id']);print([(p['amount'],p['product'],p['unit']) for p in ps])
    if 'go' not in sys.argv:return
    lines=[]
    for p in ps:
        code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{p["product"]}'))['data']['code']);lines.append(product_line(p,p['amount'],code))
    try: await append(a,ap,await read(a,ap),lines);print('ok')
    except Exception as e: print('ERR',repr(e)[:500]);print(getattr(e,'body',None) or getattr(e,'response',None))
asyncio.run(main())
