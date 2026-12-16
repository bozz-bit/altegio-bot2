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
580:R('Диёра','13:00',[],T,[('transfer',821000)],S(total=821000),AB('Комплекс 1',5,None,2662000),N('09.01.2027','13:00','Комплекс 1')),
581:R('Мухайе','13:00',[],T,[('transfer',705000)],S(total=705000),AB('Комплекс 3',7,None,4477200),None),
582:R('Шодиябону','13:00',[('Бритьё',50000)],T,[('cash',1330000),('transfer',50000)],S(total=1380000,debt=0),AB('Комплекс 6',3,None,3059700),N('07.01.2027','13:00','Комплекс 6')),
583:R('Регина','12:30',[],A,[],None,AB('Комплекс 2',9,None),None),
584:R('Нозима','13:00',[],T,[('transfer',1000000)],S(total=1000000,debt=0),AB('Комплекс 1',9,None,4138200),N('09.01.2027','12:00','Комплекс 1')),
585:R('Гулрух','14:00',[],T,[('transfer',777000)],S(total=777000),AB('Комплекс 1',9,None,4138200),N('16.01.2027','14:00','Комплекс 1')),
586:R('Муслимахон','15:15',[('Акция Подмышки + Бикини',250000)],P,[('transfer',250000)],S(pledge=300000,method='transfer',total=550000),None,N('01.01.2027','13:30','Зона L')),
587:R('Шахризода','13:00',[],T,[('transfer',600000)],S(total=600000,debt=362000),AB('Комплекс 1',5,3,2662000),N('04.01.2027','13:00','Комплекс 1')),
589:R('Шохсанам','13:30',[],T,[('cash',305000)],S(total=305000,debt=0),AB('Зона M',5,3,1535000),N('04.01.2027','14:30','Зона M')),
591:R('Райхан','14:00',[('Акция Подмышки + Бикини + Голени',371000)],P,[('cash',371000)],S(pledge=301000,method='cash',total=672000),None,N('05.01.2027','14:00','Комплекс 2')),
592:R('Жасмина','15:00',[],T,[('transfer',1500000)],S(total=1500000,debt=0),AB('Комплекс 6',5,None,4774000),N('05.01.2027','15:00','Комплекс 6')),
593:R('Чарос','16:00',[],A,[],None,AB('Комплекс 1',5,None),None),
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
