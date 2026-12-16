# One-off (owner 12.12): close Шахрисабз (1188295) for 11.12 only. Branch NOT added to the bot.
import asyncio,os,sys,time
sys.path.insert(0,'.');sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
from dotenv import load_dotenv; load_dotenv('.env')
from zoneinfo import ZoneInfo
from datetime import date
import locations
LOC=1188295;GROUP=-1002463366233
locations.LOCATIONS[LOC]='Lalaser Land Ташкент Айбек Шахрисабз, 3'
from storage import Store
from auto_closing import AutoCloser
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
from telethon import TelegramClient
from sh11 import C
OWNER=789661700
S='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
async def main():
    ids=[int(x) for x in sys.argv[1:]] or list(C)
    tg=TelegramClient(S+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await tg.connect()
    st=Store('data/bot.sqlite3');cp=CachedParser(st.db)
    tz=ZoneInfo(os.getenv("BUSINESS_TIMEZONE","Asia/Qyzylorda"))
    ac=AutoCloser(st,None,{OWNER},tz)
    for mid in ids:
        ap,body=C[mid]
        m=await tg.get_messages(GROUP,ids=mid); text=m.message
        key=f'group:{GROUP}:{mid}'
        with st.db:
            st.db.execute('''INSERT OR IGNORE INTO auto_cases(source_key,watch_id,owner,chat,location,day,next_text,updated,history,retry_after)
              VALUES (?,NULL,?,?,?,?,?,?,'[]',?)''',(key,OWNER,OWNER,LOC,'2026-12-11',text,time.time(),time.time()+86400*365))
            cid=st.db.execute('select id from auto_cases where source_key=?',(key,)).fetchone()[0]
            st.db.execute("update auto_cases set state='queued',history='[]',question=NULL,next_text=?,retry_after=? where id=? and state not in ('done','archived')",(text,time.time()+86400*365,cid))
        cp.remember_reviewed(text,expand_report(body),owner=OWNER,location=LOC,reviewer='claude-manual-2026-12-12',history=[],
                             memories=memory_context(st,OWNER,LOC,text,[],relevant_only=True))
        case=ac.queue.case(cid)
        if case['state']!='queued': print(mid,cid,'skip',case['state']); continue
        await ac.process(case)
        r=st.db.execute('select state,appointment,question,result from auto_cases where id=?',(cid,)).fetchone()
        print('==',mid,cid,body['name'],r[0],'appt',r[1],'(ожид',ap,')');print('  ',(r[2] or '')[:300]);print('  ',(r[3] or '')[:700])
    await tg.disconnect()
asyncio.run(main())
