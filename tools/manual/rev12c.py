import sys,json
sys.path.insert(0,'.')
src=open('C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/review.py',encoding='utf-8').read()
exec(src.split('C={')[0].replace("D='08.12.2026'","D='12.12.2026'"))
from storage import Store
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
P=['promo']; A=['ab']; T=['ab','topup']; NEW=['ab','new']
C={
596:R('Диана','16:00',[],NEW,[('cash',660000)],S(total=660000,debt=0),AB('Зона L',5,1,1660000,1000000),N('08.01.2027','16:00','Зона L')),
598:R('Зухро','14:30',[('Акция Подмышки + Бикини + Голени',300000)],P,[('transfer',300000)],S(total=300000),None,None),
599:R('Ирина','15:00',[('Зона L',332000)],[],[('transfer',232000)],S(deposit=100000,total=232000),None,None),
600:R('Азиза','15:30',[('Акция Все тело без ограничений',650000)],P,[('cash',650000)],S(pledge=478000,method='cash',total=1128000),None,N('05.01.2027','14:20','Комплекс 3')),
601:R('Дилноза','16:30',[('Зона L',332000)],[],[('transfer',332000)],S(pledge=168000,method='transfer',total=500000),None,N('26.01.2027','15:00','Зона L')),
602:R('Дильноза','16:40',[('Бритьё',50000)],T,[('transfer',1543000)],S(total=1543000),AB('Комплекс 6',5,None,4774000),N('06.01.2027','16:00','Комплекс 6')),
603:R('Мохинур','17:00',[],T,[('cash',1600000)],S(total=1600000,debt=854000),AB('Комплекс 5',9,3,6156000),N('05.01.2027','14:30','Комплекс 5')),
604:R('Дильфуза','17:30',[],NEW,[('cash',400000)],S(total=400000),AB('Зона M',3,1,None,200000),N('05.01.2027','18:30','Зона M')),
615:R('Умида','13:00',[],A,[],None,AB('Комплекс 2',5,1),N('16.01.2027',None,'Комплекс 2')),
616:R('Милана','14:00',[],A,[],None,AB('Комплекс 2',7,None),N('10.01.2027','14:00','Комплекс 2')),
}
ids=[int(x) for x in sys.argv[1:] if x.isdigit()] or list(C)
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
from datetime import date
from rules import build_plan
for cid in ids:
    body=C[cid]
    owner,loc,nt,state=st.db.execute('select owner,location,next_text,state from auto_cases where id=?',(cid,)).fetchone()
    if state not in ('queued','manual_review','needs_answer','blocked'): print(cid,'skip',state); continue
    p=expand_report(body); pl=build_plan(p,date(2026,12,12),loc)
    if pl.questions: print(cid,'Q:',pl.questions); continue
    if 'go' in sys.argv:
        cp.remember_reviewed(nt,p,owner=owner,location=loc,reviewer='claude-manual-2026-12-12',history=[],
                             memories=memory_context(st,owner,loc,nt,[],relevant_only=True))
        with st.db: st.db.execute("update auto_cases set state='queued',history='[]',question=NULL,retry_after=0,notified=0 where id=?",(cid,))
    print(cid,'ok',[s.kind for s in pl.steps])
