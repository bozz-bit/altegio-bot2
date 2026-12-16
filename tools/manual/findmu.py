import asyncio,os,sys
from datetime import timezone,timedelta,datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
TZ=timezone(timedelta(hours=5))
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    found=[]
    async for d in c.iter_dialogs():
        t=(d.name or '').lower()
        if 'улуг' in t or 'мирзо' in t or 'горьк' in t: found.append(d); print(d.id,repr(d.name))
    for d in found:
        if 'отч' not in d.name.lower(): continue
        print('########',d.id,d.name)
        ms=[]
        async for m in c.iter_messages(d.id,offset_date=datetime(2026,12,13,0,0,tzinfo=TZ),limit=200):
            if m.date.astimezone(TZ).date()<datetime(2026,12,12).date(): break
            ms.append(m)
        for m in reversed(ms):
            print(f'--- {m.id} {m.date.astimezone(TZ):%H:%M} {"[photo]" if m.photo else ""}')
            if m.message: print(m.message)
    await c.disconnect()
asyncio.run(main())
