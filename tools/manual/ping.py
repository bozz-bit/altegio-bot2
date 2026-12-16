import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
import report_parser as rp
async def main():
    for model in [m for m in (rp.MODEL, rp.BACKUP_MODEL) if m]:
        try:
            r=await rp.client().chat.completions.create(model=model,messages=[{'role':'user','content':'ok'}],max_tokens=5)
            print(model,'OK')
        except Exception as e:
            body=getattr(e,'body',None)
            print(model,'ERR',getattr(e,'status_code',None),str(body or e)[:400])
asyncio.run(main())
