import asyncio,os,sys
from datetime import datetime,timezone,timedelta
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from pathlib import Path
from telethon import TelegramClient
ROOT=Path('.')
GROUPS={-1003151093479:'Коканд',-1003790616028:'Андижан'}
start=datetime(2026,12,8,tzinfo=timezone(timedelta(hours=5)))
async def main():
    c=TelegramClient(str(ROOT/'data/telegram-user'),int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),
        receive_updates=False,request_retries=0,connection_retries=1,flood_sleep_threshold=0,device_model='Asus VivoBook S 15',app_version='15')
    await c.connect(); assert await c.is_user_authorized()
    for g,name in GROUPS.items():
        before=await c.get_messages(g,limit=1,offset_date=start)
        n=0
        async for m in c.iter_messages(g,min_id=before[0].id if before else 0,reverse=True,limit=300):
            if m.date.astimezone(start.tzinfo).date()==start.date(): n+=1
        print(g,name,'cursor',before[0].id if before else 0,before[0].date if before else None,'msgs on 08.12:',n)
    await c.disconnect()
asyncio.run(main())
