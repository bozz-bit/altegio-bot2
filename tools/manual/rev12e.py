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
621:R('Мохирахон','17:30',[],T,[('transfer',944000)],S(total=944000,debt=0),AB('Комплекс 6',5,None,4774000),N('17.01.2027','10:00','Комплекс 6')),
622:R('Зилола','17:30',[],T,[('transfer',500000)],S(total=500000),AB('Комплекс 1',9,None,4138200),N('09.01.2027','17:00','Комплекс 1')),
623:R('Екатерина','18:00',[],T,[('transfer',930000)],S(total=930000),AB('Комплекс 2',5,None,3088800),N('16.01.2027','18:00','Комплекс 2')),
624:R('Шахноза','15:00',[('Акция Подмышки + Бикини',200000)],P,[('transfer',200000)],S(total=200000),None,N('09.01.2027',None,None)),
625:R('Ширина','15:30',[('Акция Подмышки + Бикини',170000)],P,[('cash',120000)],S(deposit=50000,total=120000),None,N('09.01.2027',None,None)),
626:R('Шодиёна','16:30',[('Акция Все тело без ограничений',500000)],P,[('transfer',500000)],S(total=500000),None,N('09.01.2027',None,None)),
628:R('Жулдыз','18:30',[],NEW,[('cash',502000)],S(total=502000),AB('Зона L',3,1,None,200000),N('05.01.2027','19:00','Зона L')),
629:R('Шахло','18:30',[],A,[],None,AB('Комплекс 1',9,3),None),
632:R('Хакан','19:00',[],T,[('cash',999000)],S(total=999000),AB('Комплекс 6',5,None,5107200),N('24.01.2027','13:00','Комплекс 6')),
631:R('Сарби','19:00',[('Отбеливание L',245000)],(),[('transfer',245000)],S(total=245000),None,N('22.12.2026','14:00','Отбеливание L')),
607:R('Файоза','13:30',[('Зона L',332000)],(),[('cash',150000),('transfer',182000)],S(total=332000),None,N('12.01.2027','13:30','Зона L')),
610:R('Азиза','16:00',[('Комплекс 1',605000)],(),[('transfer',500000)],S(deposit=105000,total=500000),None,N('03.01.2027','16:00','Комплекс 1')),
594:R('Муниса','16:30',[('Комплекс 1',847000)],(),[('transfer',647000)],S(deposit=200000,total=647000),None,None),
633:R('Нигора','18:00',[],T,[('transfer',800000)],S(total=800000,debt=1200000),AB('Комплекс 6',9,None,7421400),N('09.01.2027','18:00','Комплекс 6')),
630:R('Ойгуль','18:00',[],T,[('cash',505000)],S(total=505000,debt=0),AB('Комплекс 1',7,None,3472700),N('21.01.2027','18:00','Комплекс 1')),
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
