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
590:R('Севара','14:30',[('Зона L',342000)],[],[('cash',170000)],S(deposit=172000,total=170000),None,None),
595:R('Комола','16:10',[],T,[('cash',500000)],S(total=500000,debt=231000),AB('Комплекс 1',5,None,2662000),N('09.01.2027','15:00','Комплекс 1')),
605:R('Лобар','12:00',[],T,[('cash',720000)],S(total=720000,debt=0),AB('Комплекс 3',5,None,3432000),N('22.01.2027','13:00','Комплекс 3')),
606:R('Бону','13:00',[('Акция Бикини полностью',200000)],P,[('cash',150000)],S(deposit=50000,total=150000),None,N('03.01.2027',None,None)),
609:R('Febrelyn','15:00',[('Акция Подмышки + Бикини',250000)],P,[('transfer',250000)],S(total=250000),None,N('03.01.2027',None,None)),
611:R('Фания','09:45',[],T,[('transfer',1010000)],S(total=1010000,debt=1009480),AB('Комплекс 2',7,None,4029480),N('09.01.2027','10:00','Комплекс 2')),
612:R('Азиза','10:30',[],NEW,[('transfer',1493000)],S(total=1493000,debt=2984200),AB('Комплекс 3',7,1,4477200),N('10.01.2027','16:00','Комплекс 3')),
613:R('Гулхае','12:00',[],T,[('cash',900000)],S(total=900000,debt=900000),AB('Комплекс 2',5,None),None),
617:R('Шахноза','15:00',[('Акция Подмышки + Бикини',200000)],P,[('transfer',200000)],S(total=200000),None,None),
618:R('Мадина','15:40',[('Акция Подмышки + Бикини',200000),('Бритьё',55000)],P,[('cash',255000)],S(pledge=335200,method='cash',total=590200),None,N('02.01.2027','14:30','Комплекс 3')),
619:R('Бахора','17:40',[],NEW,[('cash',800000)],S(total=800000,debt=1412000),AB('Комплекс 1',5,1,2662000,450000),N('12.01.2027',None,'Комплекс 1')),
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
