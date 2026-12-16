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
570:R('Фарангиз','09:00',[('Акция Все тело без ограничений',650000)],P,[('transfer',650000)],S(pledge=400000,method='transfer',total=1050000),None,N('11.01.2027','18:00','Комплекс 6')),
565:R('Шахзода','10:30',[],T,[('transfer',766000)],S(total=766000,debt=0),AB('Комплекс 3',5,None,3432000),N('10.02.2027','17:00','Комплекс 3')),
566:R('Динара','09:30',[],T,[('cash',535000)],S(total=535000),AB('Комплекс 4',3,None,2287020),N('10.02.2027','10:00','Комплекс 4')),
567:R('Рухшона','09:00',[('Акция Одна зона',170000)],P,[('cash',170000)],S(pledge=100000,method='cash',total=270000),None,N('05.01.2027','09:00','Зона L')),
576:R('Дилнура','09:50',[('Акция Подмышки + Бикини',200000)],P,[('cash',200000)],S(pledge=300000,method='cash',total=500000),None,N('01.01.2027','10:00','Комплекс 1')),
577:R('Диля','10:20',[],A,[],None,AB('Комплекс 2',None,None),N('09.01.2027','11:00','Комплекс 2')),
574:R('Раййона','10:30',[('Акция Подмышки + Бикини',200000)],P,[('cash',200000)],S(pledge=200000,method='cash',total=400000),None,N('04.01.2027','13:00','Комплекс 1')),
578:R('Мубина','13:00',[],NEW,[('cash',1000000)],S(total=1000000,debt=1997700),AB('Комплекс 1',7,1,3472700,475000),N('12.01.2027','11:00','Комплекс 1')),
579:R('Фарангиз','12:30',[('Акция Бикини полностью',171000)],P,[('transfer',121000)],S(deposit=50000,total=121000),None,N('06.01.2027','12:00',None)),
572:R('Маржона','12:00',[],T,[('transfer',839000)],S(total=839000,debt=0),AB('Комплекс 2',3,None,1979640),N('05.01.2027','13:00','Комплекс 2')),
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
