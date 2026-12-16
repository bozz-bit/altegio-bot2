import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from financial_context import financial_context
async def main():
    for arg in sys.argv[1:]:
        L,R,AB=map(int,arg.split(':'))
        a=Altegio(location_id=L);raw=await a._raw_record(R)
        try: f=await financial_context(a,raw,AB,None,None);print(arg,'debt',f.get('debt'),{k:v for k,v in f.items() if k!='debt' and not isinstance(v,(list,dict))})
        except Exception as e: print(arg,'ERR',repr(e)[:200])
asyncio.run(main())
