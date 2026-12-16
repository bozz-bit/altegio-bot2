import asyncio,os,sys
from datetime import timezone,timedelta,datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
TZ=timezone(timedelta(hours=5))
G=[(1188295,-1002463366233),(1270080,-1002351170553),(1313023,-1002501278654),(1313025,-1002442396185),(1349845,-1003842172887),
   (1095098,-1002440375095),(1344725,-1003827512595),(1285968,-1002263722109),(1285969,-1002628891272)]
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for loc,g in G:
        ms=[]
        async for m in c.iter_messages(g,offset_date=datetime(2026,12,14,0,0,tzinfo=TZ),limit=300):
            if m.date.astimezone(TZ).date()<datetime(2026,12,13).date(): break
            ms.append(m)
        print(f'######## {loc} {g} msgs={len(ms)}')
        for m in reversed(ms):
            u=await m.get_sender()
            print(f'--- {m.id} {m.date.astimezone(TZ):%H:%M} {getattr(u,"first_name","") or ""} {"[photo]" if m.photo else ""} {"reply:"+str(m.reply_to_msg_id) if m.reply_to_msg_id else ""}')
            if m.message: print(m.message)
    await c.disconnect()
asyncio.run(main())
