import asyncio,os,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
db=sqlite3.connect('data/bot.sqlite3'); pairs={}
for wid,key in db.execute("select watch_id,source_key from auto_cases where day='2026-12-12' and state='done'"):
    r=db.execute('select group_id,message_id from watch_reports where id=?',(wid,)).fetchone() if wid else None
    if not r: _,g,m=key.split(':'); m=int(m); r=(int(g),8810 if m==88102 else m)
    pairs.setdefault(r[0],set()).add(r[1])
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect(); miss=[]
    for g,ms in pairs.items():
        for m in await c.get_messages(g,ids=sorted(ms)):
            if m is None: continue
            mine=any(r.chosen_order is not None for r in (m.reactions.results if m.reactions else []))
            if not mine: miss.append(f'{g}:{m.id}')
        missing=[x for x in sorted(ms) if x not in {mm.id for mm in await c.get_messages(g,ids=sorted(ms)) if mm}]
        if missing: print('deleted',g,missing)
    print('MISS',' '.join(miss))
    await c.disconnect()
asyncio.run(main())
