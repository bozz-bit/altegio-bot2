import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import timezone,timedelta
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
TZ=timezone(timedelta(hours=5))
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for g in (int(x) for x in sys.argv[1:]):
        print('########',g)
        async for m in c.iter_messages(g,limit=int(os.getenv('LIM','60'))):
            print('---',m.id,m.date.astimezone(TZ).strftime('%d.%m %H:%M'),'PHOTO' if m.photo else '', (m.message or '').replace('\n',' / ')[:600])
    await c.disconnect()
asyncio.run(main())
