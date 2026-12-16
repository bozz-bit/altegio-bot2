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
388:R('Гулхумор','09:00',[('Зона L',332000)],[],[('transfer',32000)],S(deposit=300000,pledge=332000,method='transfer',total=364000),None,N('07.01.2027','09:00','Зона L')),
389:R('Хуснора','11:00',[('Акция Подмышки + Бикини',250000)],P,[('cash',250000)],S(total=250000),None,N('06.01.2027','11:30','Комплекс 1')),
390:R('Анорхон','13:30',[],T,[('cash',1200000)],S(total=1200000),AB('Комплекс 1',9,None,4138200),N('19.01.2027','19:00','Комплекс 1')),
391:R('Райхона','12:00',[('Акция Одна зона',171000)],P,[('cash',171000)],S(pledge=109000,method='cash',total=280000),None,N('06.01.2027','12:00','Зона L')),
392:R('Хушноза','14:40',[('Акция Подмышки + Бикини',250000),('Бритье',35000),('Станок',5000)],P,[('transfer',290000)],S(pledge=188000,method='transfer',total=478000),None,N('07.01.2027','11:00','Комплекс 6')),
393:R('Шахло','16:30',[('Зона L',332000)],[],[('cash',230000)],S(deposit=102000,total=230000),None,None),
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
