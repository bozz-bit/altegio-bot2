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
    for g in map(int,sys.argv[1:]):
        ms=[]
        async for m in c.iter_messages(g,limit=200):
            if m.date.astimezone(TZ).date()<datetime(2026,12,12).date(): break
            if m.date.astimezone(TZ).date()>datetime(2026,12,12).date() and m.date.astimezone(TZ).hour>=9: continue
            ms.append(m)
        print(f'######## {g} msgs={len(ms)}')
        for m in reversed(ms):
            u=await m.get_sender()
            print(f'--- {m.id} {m.date.astimezone(TZ):%H:%M} {getattr(u,"first_name","") or ""} {"[photo]" if m.photo else ""} {"reply:"+str(m.reply_to_msg_id) if m.reply_to_msg_id else ""} {("grp"+str(m.grouped_id)) if m.grouped_id else ""}')
            if m.message: print('   '+m.message[:600].replace('\n',' / '))
    await c.disconnect()
asyncio.run(main())
