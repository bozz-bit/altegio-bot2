import asyncio,os,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
db=sqlite3.connect('data/bot.sqlite3')
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for cid in map(int,sys.argv[1:]):
        g,mid=db.execute('select r.group_id,r.message_id from auto_cases a join watch_reports r on r.id=a.watch_id where a.id=?',(cid,)).fetchone()
        m=await c.get_messages(g,ids=mid); u=await m.get_sender()
        print(cid,getattr(u,'first_name',None),getattr(u,'last_name',None),getattr(u,'title',None))
    await c.disconnect()
asyncio.run(main())
