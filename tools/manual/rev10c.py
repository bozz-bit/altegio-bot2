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
438:R('Ойнисо','10:00',[],NEW,[('transfer',800000),('cash',700000)],S(total=1500000),AB('Комплекс 6',7,1,6227900,350000),N('06.01.2027','16:00','Комплекс 6')),
421:R('Юлдуз','18:30',[],NEW,[('transfer',1495000)],S(total=1495000),AB('Комплекс 6',7,1,6227900,300000),None),
449:R('Малика','18:00',[],NEW,[('cash',900000)],S(total=900000,debt=5027900),AB('Комплекс 6',7,1,6227900,300000),N('15.01.2027','18:00','Комплекс 6')),
444:R('Мумтоз','12:30',[],NEW,[('cash',420000)],S(total=420000,debt=1024000),AB('Зона ХL',5,2,2055000,200000),N('11.01.2027','11:00','Зона ХL')),
}
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
from datetime import date
from rules import build_plan
bad=[]
for cid,body in C.items():
    owner,loc,h,nt,state=st.db.execute('select owner,location,history,next_text,state from auto_cases where id=?',(cid,)).fetchone()
    if state not in ('queued','manual_review'): print(cid,'skip',state); continue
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
