import asyncio,os,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import datetime
from zoneinfo import ZoneInfo
from telethon import TelegramClient
TZ=ZoneInfo('Asia/Qyzylorda')
G={1095098:-1002143949036,1313023:-1002766355005,1285968:-1002544560763}
async def main():
    c=TelegramClient('data/telegram-user',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for loc,g in G.items():
        ent=await c.get_entity(g)
        print('#####',loc,g,ent.title)
        msgs=[]
        async for m in c.iter_messages(g,limit=200):
            d=m.date.astimezone(TZ)
            if d.date()<datetime(2026,12,16).date(): break
            if d.date()==datetime(2026,12,16).date(): msgs.append(m)
        for m in reversed(msgs):
            print(f'--- {m.id} {m.date.astimezone(TZ):%H:%M} reply={m.reply_to_msg_id if m.reply_to else None}')
            print(m.message)
    await c.disconnect()
asyncio.run(main())
