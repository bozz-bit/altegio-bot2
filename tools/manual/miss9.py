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
397:R('Нозанин','16:30',[],A,[],S(debt=0),AB('Комплекс 1',7,7),None),
398:R('Фарангиз','12:00',[],A,[],S(debt=0),AB('Комплекс 1',7,6),N('14.01.2027','13:30','Комплекс 1')),
399:R('Муштари','10:30',[],T,[('cash',100000)],S(total=100000,debt=43000),AB('Зона S',7,4,693000),N('06.01.2027','10:30','Зона S')),
400:R('Зара','17:35',[('Бритье',30000),('Станок',5000)],NEW,[('transfer',796000)],S(deposit=35000,total=796000,debt=1582000),AB('Зона L',9,1,2378000),N('06.01.2027','17:00','Зона L')),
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
