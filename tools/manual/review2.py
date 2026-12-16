import sys,json
sys.path.insert(0,'.')
src=open('C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/review.py',encoding='utf-8').read()
exec(src.split('C={')[0])
from storage import Store
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
C={
291:R('Рухсат','11:00',[],['ab'],[],S(debt=0),AB(None,7,5),N('16.12.2026','12:00','Отбеливание Комплекс 1')),
298:R('Марджона','12:25',[('Акция Бикини полностью',250000)],['promo'],[('cash',250000)],S(pledge=200000,method='cash',total=450000),None,N('08.01.2027',None,'Комплекс 1')),
323:R('Рухшона','16:20',[],['ab','new'],[('cash',346000)],S(total=346000,debt=3481200),AB('Комплекс 3',7,1,4477200,650000),N('13.01.2027','15:00','Комплекс 3')),
325:R('Дурдона','18:45',[('Акция Подмышки + Бикини',250000)],['promo'],[('transfer',180000),('cash',20000)],S(deposit=50000,pledge=200000,method='transfer',total=400000),None,N('25.01.2027','16:00','Комплекс 1')),
}
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
from datetime import date
from rules import build_plan
for cid,body in C.items():
    owner,loc,h,nt=st.db.execute('select owner,location,history,next_text from auto_cases where id=?',(cid,)).fetchone()
    h=json.loads(h); p=expand_report(body)
    pl=build_plan(p,date(2026,12,8),loc)
    print(cid,'Q:',pl.questions,[s.kind for s in pl.steps])
    if 'go' in sys.argv and not pl.questions:
        cp.remember_reviewed(nt,p,owner=owner,location=loc,reviewer='claude-manual-2026-12-09',history=h,
                             memories=memory_context(st,owner,loc,nt,h,relevant_only=True))
        with st.db: st.db.execute("update auto_cases set state='queued',retry_after=0,notified=0 where id=?",(cid,))
        print('  queued')
