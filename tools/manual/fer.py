import asyncio,os,sys
from datetime import datetime,timezone,timedelta
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
G=-1002551645232
async def main():
    c=TelegramClient('data/telegram-user',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False,request_retries=0,connection_retries=1,flood_sleep_threshold=0,device_model='Asus VivoBook S 15',app_version='15')
    await c.connect(); assert await c.is_user_authorized()
    since=datetime(2026,12,9,0,0,tzinfo=timezone(timedelta(hours=5)))
    rows=[]
    async for m in c.iter_messages(G,limit=200):
        if m.date<since: print('BEFORE',m.id,m.date.astimezone(since.tzinfo)); break
        rows.append(m)
    for m in reversed(rows): print('MSG',m.id,m.date.astimezone(since.tzinfo).strftime('%d.%m %H:%M'),repr((m.message or '')[:90]))
    await c.disconnect()
asyncio.run(main())
