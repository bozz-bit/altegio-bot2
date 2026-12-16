import sys,json
sys.path.insert(0,'.')
src=open('C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/review.py',encoding='utf-8').read()
exec(src.split('C={')[0].replace("D='08.12.2026'","D='10.12.2026'"))
from storage import Store
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
P=['promo']; A=['ab']; T=['ab','topup']; NEW=['ab','new']
C={
455:R('Мохинур','11:00',[],T,[('transfer',1500000)],S(total=1500000,debt=4121400,before=5621400),AB('Комплекс 6',9,None,7421400),N('21.12.2026','11:30','Комплекс 6')),
438:R('Ойнисо','10:00',[],NEW,[('transfer',800000),('cash',700000)],S(total=1500000),AB('Комплекс 6',7,1,6227900,350000),N('06.01.2027','16:00','Комплекс 6')),
440:R('Сардор','14:00',[],T,[('transfer',660000)],S(total=660000,debt=0,before=337000),AB('Комплекс 1',5,None,2662000),N('14.01.2027','14:00','Комплекс 1')),
448:R('Рухшона','16:00',[],A,[],None,AB('Комплекс 2',9,None),N('10.02.2027','16:00','Комплекс 2')),
437:R('Мадинахон','18:45',[],T,[('cash',1200000)],S(total=1200000,debt=2076680,before=3276680),AB('Комплекс 2',9,None,4801680),N('10.01.2027','18:00','Комплекс 2')),
432:R('Малика Акбарова','11:00',[],NEW,[('cash',350000),('transfer',650000)],S(total=1000000),AB('Комплекс 1',7,1,None,200000),N('15.01.2027','11:00','Комплекс 1')),
424:R('Сарвиноз','13:00',[('Зона L',332000)],[],[('cash',132000)],S(deposit=200000,pledge=50000,method='cash',total=182000),None,N('22.01.2027','13:00','Зона L')),
425:R('Мохида','14:15',[('Акция Все тело без ограничений',650000)],P,[('transfer',650000)],S(pledge=200000,method='transfer',total=850000),None,N('03.01.2027','14:00','Комплекс 6')),
426:R('Мохира','17:00',[('Акция Бикини полностью',200000)],P,[('cash',200000)],S(total=200000),None,None),
403:R('Азиза','19:00',[('Акция 4 зоны',371000)],P,[('cash',171000),('transfer',200000)],S(pledge=300000,method='cash',total=671000),None,N('10.01.2027','19:00','Комплекс 5')),
404:R('Муслима','10:00',[('Акция Все тело без ограничений',500000)],P,[('cash',500000)],S(pledge=100000,method='cash',total=600000),None,N('08.01.2027','10:00','Комплекс 5')),
406:R('Муниса','15:30',[('Акция Подмышки + Бикини',200000)],P,[('cash',200000)],S(pledge=170000,method='transfer',total=370000),None,N('05.01.2027','15:00','Комплекс 1')),
408:R('Дильнура','13:30',[('Акция Подмышки + Бикини + Руки',400000)],P,[('cash',350000)],S(deposit=50000,total=350000),None,N('12.01.2027','13:30','Комплекс 1')),
}
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
from datetime import date
from rules import build_plan
bad=[]
for cid,body in C.items():
    owner,loc,h,nt,state=st.db.execute('select owner,location,history,next_text,state from auto_cases where id=?',(cid,)).fetchone()
    if state!='queued': print(cid,'skip',state); continue
    h=json.loads(h) if h else []
    try:
        p=expand_report(body); pl=build_plan(p,date(2026,12,10),loc)
    except Exception as e:
        bad.append(cid);print(cid,'ERR',e);continue
    if pl.questions: bad.append(cid); print(cid,'Q:',pl.questions)
    elif 'go' in sys.argv:
        cp.remember_reviewed(nt,p,owner=owner,location=loc,reviewer='claude-manual-2026-12-10',history=h,
                             memories=memory_context(st,owner,loc,nt,h,relevant_only=True))
        with st.db: st.db.execute("update auto_cases set state='queued',retry_after=0,notified=0 where id=?",(cid,))
print('ok',len(C)-len(bad),'bad',bad)
