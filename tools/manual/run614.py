# One-off: owner said 12.12 «тот который у мастера стоит»; report sender is Диера → record 688119210.
import asyncio,sys,os,time
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from zoneinfo import ZoneInfo
import auto_closing
from storage import Store
from auto_closing import AutoCloser
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
P=['promo']
def R(D,name,time,services=(),flags=(),pay=(),sums=None,ab=None,next=None):
    return dict(name=name,time=time,date=D,services=[dict(n=n,p=p) for n,p in services],flags=list(flags),
                pay=[dict(m=m,a=a) for m,a in pay],sums=sums,ab=ab,next=next,learn=[],ask=[])
def S(deposit=None,pledge=None,method=None,total=None,debt=None,prepay=None,before=None):
    return dict(deposit=deposit,pledge=pledge,method=method,total=total,debt=debt,prepay=prepay,before=before)
BODY=R('12.12.2026','Жасмин','11:20',[('Акция Подмышки + Бикини',250000)],P,[('transfer',250000)],S(total=250000),None,None)
TARGET=688119210
orig=auto_closing.match_report
async def pick(parsed,alt,today):
    return await alt.get_appointment(TARGET)
auto_closing.match_report=pick
async def main():
    st=Store('data/bot.sqlite3');cp=CachedParser(st.db);cid=614
    owner,loc,nt=st.db.execute('select owner,location,next_text from auto_cases where id=?',(cid,)).fetchone()
    p=expand_report(BODY)
    if 'go' not in sys.argv:
        from rules import build_plan; from datetime import date
        pl=build_plan(p,date(2026,12,12),loc); print(pl.questions,[s.kind for s in pl.steps]); return
    cp.remember_reviewed(nt,p,owner=owner,location=loc,reviewer='claude-manual-2026-12-12',history=[],
                         memories=memory_context(st,owner,loc,nt,[],relevant_only=True))
    with st.db: st.db.execute("update auto_cases set state='queued',question=NULL,history='[]',retry_after=? where id=?",(time.time()+86400*365,cid))
    ac=AutoCloser(st,None,{owner},ZoneInfo(os.getenv("BUSINESS_TIMEZONE","Asia/Qyzylorda")))
    await ac.process(ac.queue.case(cid))
    print(cid,st.db.execute('select state,question,result from auto_cases where id=?',(cid,)).fetchone())
asyncio.run(main())
