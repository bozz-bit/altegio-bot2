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
386:R('Камила','14:00',[],T,[('cash',1280000)],S(total=1280000,debt=1280000),AB('Комплекс 5',5,2,3960000),N('01.02.2027',None,'Комплекс 5')),
396:R('Алия','19:00',[('Акция Все тело без ограничений',500000)],P,[('cash',500000)],S(total=500000),None,None),
}
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
from datetime import date
from rules import build_plan
bad=[]
for cid,body in C.items():
    owner,loc,h,nt=st.db.execute('select owner,location,history,next_text from auto_cases where id=?',(cid,)).fetchone()
    h=json.loads(h); p=expand_report(body)
    pl=build_plan(p,date(2026,12,9),loc)
    if pl.questions: bad.append(cid); print(cid,'Q:',pl.questions)
    elif 'go' in sys.argv:
        cp.remember_reviewed(nt,p,owner=owner,location=loc,reviewer='claude-manual-2026-12-09',history=h,
                             memories=memory_context(st,owner,loc,nt,h,relevant_only=True))
        with st.db: st.db.execute("update auto_cases set state='queued',retry_after=0,notified=0 where id=?",(cid,))
print('ok',len(C)-len(bad),'bad',bad)
