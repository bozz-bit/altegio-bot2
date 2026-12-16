import sys; sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad'); import nopay16
import sys; sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad'); import approve15
# Owner 13.12 «Закрывай визиты за 13.12»: manual reviewed parses for connected-branch cases (AI gateway parses failed rules).
import asyncio,os,sys,time,logging
logging.basicConfig(level=logging.WARNING)
sys.path.insert(0,'.');sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
from dotenv import load_dotenv; load_dotenv('.env')
from zoneinfo import ZoneInfo
import auto_closing
from c16 import C
CUR={}
async def _pick(parsed,alt,today): return await alt.get_appointment(CUR['ap'])
auto_closing.match_report=_pick
from storage import Store
from auto_closing import AutoCloser
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
async def main():
    want=[int(x) for x in sys.argv[1:]]
    st=Store('data/bot.sqlite3');cp=CachedParser(st.db)
    for cid in want:
        ap,body=C[cid];CUR['ap']=ap
        owner,loc,nt,state=st.db.execute('select owner,location,next_text,state from auto_cases where id=?',(cid,)).fetchone()
        if state in ('done','archived','reading'): print(cid,'skip',state);continue
        ac=AutoCloser(st,None,{owner},ZoneInfo(os.getenv("BUSINESS_TIMEZONE","Asia/Qyzylorda")))
        with st.db: st.db.execute("update auto_cases set state='queued',history='[]',question=NULL,retry_after=? where id=?",(time.time()+86400*365,cid))
        cp.remember_reviewed(nt,expand_report(body),owner=owner,location=loc,reviewer='claude-manual-2026-12-15b',history=[],
                             memories=memory_context(st,owner,loc,nt,[],relevant_only=True))
        try: await ac.process(ac.queue.case(cid))
        except Exception as e: print('EXC',cid,repr(e)[:200])
        r=st.db.execute('select state,appointment,question,result from auto_cases where id=?',(cid,)).fetchone()
        print('==',cid,body['name'],r[0],'appt',r[1],'(ожид',ap,')');print('  Q:',(r[2] or '')[:300].replace('\n',' '));print('  R:',(r[3] or '')[:500].replace('\n',' | '))
asyncio.run(main())
