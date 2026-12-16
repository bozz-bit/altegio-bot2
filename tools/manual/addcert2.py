# addcert2.py LOC RID AMOUNT... : append one certificate per AMOUNT (exact denomination) to a visit that already holds sold certificates.
import asyncio,sys,copy
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
import logging;logging.basicConfig(level=logging.DEBUG)
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import product_line, read, save_attendance
async def main():
    L,R=map(int,sys.argv[1:3]);a=Altegio(location_id=L);ap=await a.get_appointment(R);raw=await a._raw_record(R)
    for AMT in map(int,sys.argv[3:]):
        ps=await bridge_products(a,AMT,raw['staff_id']);assert len(ps)==1 and ps[0]['amount']==AMT,ps;p=ps[0]
        code=str((await a._request('GET',f'/loyalty/generate_code/{L}/{p["product"]}'))['data']['code'])
        rec=copy.deepcopy(await read(a,ap,keep_goods=True));n=len(rec['attendance_good_items'])
        rec['attendance_good_items']=rec['attendance_good_items']+[product_line(p,AMT,code)]
        try: await save_attendance(a,rec,'attendance_good_items');print(AMT,'ok, goods',n,'->',len((await read(a,ap,keep_goods=True))['attendance_good_items']))
        except Exception as e: print(AMT,'ERR',repr(e)[:400]);return
asyncio.run(main())
