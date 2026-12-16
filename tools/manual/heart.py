# Owner asked 13.12: «на все правильно закрытые отчеты поставь реакцию сердце» — 12.12 reports in state done.
import asyncio,os,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from telethon import TelegramClient, functions, types
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
db=sqlite3.connect('data/bot.sqlite3')
pairs=set();missing=[]
for cid,wid,key in db.execute("select id,watch_id,source_key from auto_cases where day='2026-12-12' and state='done'"):
    if wid:
        r=db.execute('select group_id,message_id from watch_reports where id=?',(wid,)).fetchone()
        if r: pairs.add(r); continue
    if key and key.startswith('group:'):
        _,g,m=key.split(':'); m=int(m); m=8810 if m==88102 else m; pairs.add((int(g),m)); continue
    missing.append((cid,wid,key))
print('pairs',len(pairs),'missing',missing)
async def main():
    c=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await c.connect(); ok=0
    for g,m in sorted(pairs):
        if 'go' not in sys.argv: continue
        try:
            await c(functions.messages.SendReactionRequest(peer=g,msg_id=m,reaction=[types.ReactionEmoji(emoticon='❤')]))
            ok+=1
        except Exception as e: print('ERR',g,m,repr(e)[:120])
        await asyncio.sleep(1.5)
    print('reacted',ok)
    await c.disconnect()
asyncio.run(main())
