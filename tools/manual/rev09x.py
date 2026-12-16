import sys,json
sys.path.insert(0,'.')
src=open('C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/review.py',encoding='utf-8').read()
exec(src.split('C={')[0].replace("D='08.12.2026'","D='09.12.2026'"))
from storage import Store
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
P=['promo']; A=['ab']; T=['ab','topup']; NEW=['ab','new']
C={
354:R('Фаёза','14:00',[],T,[('transfer',500000)],S(total=500000),AB('Комплекс 1',5,4,2662000),N('06.01.2027','12:00','Комплекс 1')),
}
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
from datetime import date
from rules import build_plan
bad=[]
for cid,body in C.items():
    owner,loc,h,nt,state=st.db.execute('select owner,location,history,next_text,state from auto_cases where id=?',(cid,)).fetchone()
    if state not in ('queued','manual_review','needs_answer'): print(cid,'skip',state); continue
    h=json.loads(h) if h else []
    try:
        p=expand_report(body); pl=build_plan(p,date(2026,12,9),loc)
    except Exception as e:
        bad.append(cid);print(cid,'ERR',e);continue
    if pl.questions: bad.append(cid); print(cid,'Q:',pl.questions)
    elif 'go' in sys.argv:
        cp.remember_reviewed(nt,p,owner=owner,location=loc,reviewer='claude-manual-2026-12-11',history=h,
                             memories=memory_context(st,owner,loc,nt,h,relevant_only=True))
        with st.db: st.db.execute("update auto_cases set state='queued',retry_after=0,notified=0 where id=?",(cid,))
print('ok',len(C)-len(bad),'bad',bad)
