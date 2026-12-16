import asyncio,os,sys,sqlite3
from datetime import timezone,timedelta,datetime
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
db=sqlite3.connect('data/bot.sqlite3');TZ=timezone(timedelta(hours=5))
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect()
    for loc in map(int,sys.argv[1:]):
        gs=sorted({int(k.split(':')[1]) for k, in db.execute("select source_key from auto_cases where location=? and source_key like 'group:%'",(loc,))})
        for g in gs:
            n=0;txt=[]
            async for m in c.iter_messages(g,offset_date=datetime(2026,12,13,0,0,tzinfo=TZ),limit=200):
                d=m.date.astimezone(TZ)
                if d.date()<datetime(2026,12,12).date(): break
                n+=1
                if m.message and len(m.message)>40: txt.append(d.strftime('%H:%M')+' '+m.message[:70].replace('\n',' / '))
            ent=await c.get_entity(g)
            print('==',loc,getattr(ent,'title',g),'msgs 12.12:',n,'texts:',len(txt))
            for t in txt[:3]: print('   ',t)
    await c.disconnect()
asyncio.run(main())
