import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from financial_context import financial_context
async def main():
    a=Altegio(location_id=int(sys.argv[1]));raw=await a._raw_record(int(sys.argv[2]))
    print((await financial_context(a,raw,int(sys.argv[3]),None,None))['debt'])
asyncio.run(main())
