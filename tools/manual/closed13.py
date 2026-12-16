import asyncio,os,sys,sqlite3,re
from datetime import timezone,timedelta,datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
TZ=timezone(timedelta(hours=5))
db=sqlite3.connect('data/bot.sqlite3')
UNW={1188295,1270080,1313023,1313025,1349845,1095098,1344725,1285968,1285969}
m={}
for loc,k in db.execute("select location,source_key from auto_cases where day>='2026-12-08' and source_key like 'group:%'"):
    if loc not in UNW: m.setdefault(loc,set()).add(int(k.split(':')[1]))
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for loc,gs in sorted(m.items()):
        for g in gs:
            closed=None;last=None
            async for x in c.iter_messages(g,limit=80):
                d=x.date.astimezone(TZ)
                if d.date()<datetime(2026,12,13).date(): break
                t=(x.message or '').lower()
                if last is None: last=d.strftime('%H:%M')
                if closed is None and (('студия' in t and 'закрыт' in t) or '#отч' in t or 'итог дня' in t or 'итого в кассе' in t or ('всего:' in t and 'клиент' in t)): closed=d.strftime('%H:%M')
            print(loc,g,'closed',closed,'last',last)
    await c.disconnect()
asyncio.run(main())
