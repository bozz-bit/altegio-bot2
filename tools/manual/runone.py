import asyncio,sys,os
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from zoneinfo import ZoneInfo
from storage import Store
from auto_closing import AutoCloser
async def main():
    st=Store('data/bot.sqlite3')
    for cid in map(int,sys.argv[1:]):
        owner,=st.db.execute('select owner from auto_cases where id=?',(cid,)).fetchone()
        ac=AutoCloser(st,None,{owner},ZoneInfo(os.getenv("BUSINESS_TIMEZONE","Asia/Qyzylorda")))
        await ac.process(ac.queue.case(cid))
        print(cid,st.db.execute('select state,question,result from auto_cases where id=?',(cid,)).fetchone())
asyncio.run(main())
