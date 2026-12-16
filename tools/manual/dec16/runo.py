# Close 16.12 visits of branches not connected to the bot, via the bot's own engine (no AI, appointment pinned).
import asyncio,os,sys,time,json
from pathlib import Path
sys.path.insert(0,os.getcwd());sys.path.insert(0,str(Path(__file__).parent))
from dotenv import load_dotenv; load_dotenv(Path(os.getcwd())/'.env')
from zoneinfo import ZoneInfo
import locations
from financial_context import OTHER_BRANCHES
from b16o import B
for loc in B: locations.LOCATIONS.setdefault(loc,f'Lalaser Land {OTHER_BRANCHES.get(loc,loc)}')
import auto_closing
CUR={}
async def _pick(parsed,alt,today): return await alt.get_appointment(CUR['ap'])
auto_closing.match_report=_pick
from storage import Store
from auto_closing import AutoCloser
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
from telethon import TelegramClient
async def no_ai(*a,**k): raise RuntimeError('NO_AI_MANUAL_REVIEW')
async def main():
    mode=sys.argv[1]; want=[int(x) for x in sys.argv[2:]]
    if mode=='validate':
        for loc,(g,C) in B.items():
            for mid,v in C.items():
                try: r=expand_report(v[1]); print(loc,mid,v[1]['name'],'OK q',len(r['questions']))
                except Exception as e: print(loc,mid,'BAD',repr(e)[:300])
        return
    owner=int(os.environ['ALLOWED_USER_IDS'].split(',')[0])
    st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
    assert not st.db.execute("SELECT 1 FROM executions WHERE state IN ('started','recovering')").fetchone(),'unfinished execution'
    tg=TelegramClient('data/telegram-user',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await tg.connect()
    ac=AutoCloser(st,None,{owner},ZoneInfo(os.getenv('BUSINESS_TIMEZONE','Asia/Qyzylorda')),parser=no_ai)
    for loc,(group,C) in B.items():
        for mid,(ap,body) in C.items():
            if want and mid not in want and loc not in want: continue
            CUR['ap']=ap
            text=(await tg.get_messages(group,ids=mid)).message
            key=f'group:{group}:{mid}'
            with st.db:
                st.db.execute('''INSERT OR IGNORE INTO auto_cases(source_key,watch_id,owner,chat,location,day,next_text,updated,history,retry_after)
                  VALUES (?,NULL,?,?,?,?,?,?,'[]',?)''',(key,owner,owner,loc,'2026-12-16',text,time.time(),time.time()+86400*365))
                cid=st.db.execute('select id from auto_cases where source_key=?',(key,)).fetchone()[0]
                st.db.execute("update auto_cases set state='queued',history='[]',question=NULL,next_text=?,retry_after=? where id=? and state='queued'",(text,time.time()+86400*365,cid))
            case=ac.queue.case(cid)
            if case['state']!='queued': print('SKIP',loc,mid,cid,case['state'],flush=True); continue
            if ac.queue.journal(loc,ap): print('STOP_EXISTING_JOURNAL',loc,mid,ap,flush=True); break
            cp.remember_reviewed(text,expand_report(body),owner=owner,location=loc,reviewer='claude-manual-2026-12-16o',history=[],
                                 memories=memory_context(st,owner,loc,text,[],relevant_only=True))
            try: await ac.process(case)
            except Exception as e: print('EXC',mid,repr(e)[:300],flush=True)
            r=st.db.execute('select state,appointment,question,result from auto_cases where id=?',(cid,)).fetchone()
            print('==',loc,mid,cid,body['name'],r[0],'appt',r[1],'(ожид',ap,')',flush=True)
            if r[2]: print('  Q:',r[2][:400].replace('\n',' / '),flush=True)
            if r[3]: print('  R:',r[3][:500].replace('\n',' / '),flush=True)
            if ac.queue.journal(loc,ap)=='needs_review': print('STOP_UNCERTAIN_WRITE',mid,flush=True); await tg.disconnect(); return
    await tg.disconnect()
asyncio.run(main())
