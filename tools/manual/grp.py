import asyncio,os,sys,sqlite3
from datetime import datetime,timezone,timedelta
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
db=sqlite3.connect('data/bot.sqlite3')
TZ=timezone(timedelta(hours=5))
async def main():
    c=TelegramClient('data/telegram-user',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False,request_retries=0,connection_retries=1,flood_sleep_threshold=0,device_model='Asus VivoBook S 15',app_version='15')
    await c.connect(); assert await c.is_user_authorized()
    since=datetime(2026,12,9,0,0,tzinfo=TZ); until=datetime(2026,12,10,12,0,tzinfo=TZ)
    for g in map(int,sys.argv[1:]):
        title,cursor=db.execute('select title,cursor from watch_groups where group_id=?',(g,)).fetchone()
        print('=====',title,'cursor',cursor)
        rows=[]
        async for m in c.iter_messages(g,limit=300):
            if m.date<since: break
            if m.date<until and (m.message or '').strip(): rows.append(m)
        for m in reversed(rows):
            st=db.execute('select state from watch_reports where group_id=? and message_id=?',(g,m.id)).fetchone()
            print('--',m.id,m.date.astimezone(TZ).strftime('%d.%m %H:%M'),'report:',st)
            print((m.message or '')[:500])
    await c.disconnect()
asyncio.run(main())
