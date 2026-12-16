import asyncio,os,sys,sqlite3
from datetime import timezone,timedelta
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
from telethon.tl.types import InputMessagesFilterPhotos
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
db=sqlite3.connect('data/bot.sqlite3');TZ=timezone(timedelta(hours=5))
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect(); assert await c.is_user_authorized()
    for cid in map(int,sys.argv[1:]):
        g,mid=db.execute('select r.group_id,r.message_id from auto_cases a join watch_reports r on r.id=a.watch_id where a.id=?',(cid,)).fetchone()
        src=await c.get_messages(g,ids=mid)
        print('==',cid,'msg',mid,src.date.astimezone(TZ).strftime('%H:%M'))
        cands=[src] if src.photo else []
        for rev in (False,True):
            async for m in c.iter_messages(g,offset_id=mid,reverse=rev,limit=8,filter=InputMessagesFilterPhotos()):
                cands.append(m)
        for m in sorted(cands,key=lambda m:m.id):
            dt=abs((m.date-src.date).total_seconds())
            if dt>900: continue
            f=S+f'photos/{cid}_{m.id}.jpg'
            await c.download_media(m,file=f)
            print('  photo',m.id,m.date.astimezone(TZ).strftime('%H:%M'),f'{int(dt)}s',repr((m.message or '')[:80]),f)
    await c.disconnect()
asyncio.run(main())
