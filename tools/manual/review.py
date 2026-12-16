import sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from storage import Store
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
D='08.12.2026'
def S(deposit=None,pledge=None,method=None,total=None,debt=None,prepay=None,before=None):
    return dict(deposit=deposit,pledge=pledge,method=method,total=total,debt=debt,prepay=prepay,before=before)
def AB(name,total=None,session=None,price=None,cert=None):return dict(name=name,total=total,session=session,price=price,cert=cert)
def N(date,time,service):return dict(date=date,time=time,service=service)
def R(name,time,services=(),flags=(),pay=(),sums=None,ab=None,next=None):
    return dict(name=name,time=time,date=D,services=[dict(n=n,p=p) for n,p in services],flags=list(flags),
                pay=[dict(m=m,a=a) for m,a in pay],sums=sums,ab=ab,next=next,learn=[],ask=[])
C={
294:R('Лайло','11:00',[('Акция Все тело',650000),('Бритьё',50000)],['promo'],[('transfer',700000)],S(pledge=500000,method='transfer',total=1200000),None,N('02.01.2027','11:00','Комплекс 5')),
308:R('Хожия','14:30',[],['ab','topup'],[('transfer',906000)],S(total=906000),AB('Комплекс 6',5,4,4774000),N('17.01.2027','14:00','Комплекс 6')),
317:R('Айгул','16:30',[('Акция Все тело',650000)],['promo'],[('cash',650000)],S(total=650000),None,N('29.12.2026','16:30','Комплекс 6')),
319:R('Мафтуна','15:30',[('Акция Подмышки + Бикини',200000)],['promo'],[('cash',150000)],S(deposit=50000,pledge=200000,method='cash',total=350000),None,N('05.01.2027',None,'Комплекс 1')),
321:R('Севара','15:00',[('Акция Подмышки + Бикини',200000)],['promo'],[('cash',150000)],S(deposit=50000,total=150000),None,N('05.01.2027',None,'Комплекс 1')),
322:R('Наргиза','17:00',[('Акция Все тело',650000)],['promo'],[('cash',650000)],S(pledge=200000,method='cash',total=850000),None,N('28.12.2026','17:00','Комплекс 6')),
324:R('Латофат','17:15',[('Акция 3 зоны',250000)],['promo'],[('transfer',250000)],S(pledge=200000,method='transfer',total=450000),None,None),
326:R('Сотволдиева Дилзода','13:40',[],['ab','topup'],[('transfer',3000)],S(total=3000,debt=0),AB('Комплекс 5',5,3),N('13.01.2027','10:30','Комплекс 5')),
327:R('Хусанова Наргиза','17:00',[],['ab'],[],S(debt=0),AB('Комплекс 2',9,6),N('13.01.2027','16:00','Комплекс 2')),
328:R('Махмуджанова Зиннура','18:00',[],['ab'],[],S(debt=0),AB('Комплекс 1',9,7),N('13.01.2027',None,'Комплекс 1')),
331:R('Шахзода','16:30',[],['ab','topup'],[('transfer',774000)],S(total=774000,debt=1088000),AB('Комплекс 1',5,2,2662000),N('30.12.2026','16:30','Комплекс 1')),
332:R('Эъзоза','17:00',[('Акция Подмышки + Бикини',200000)],['promo'],[('transfer',200000)],S(total=200000),None,N('30.12.2026','17:00','Комплекс 1')),
330:R('Севинч','15:10',[('Акция Все тело без ограничений',600000)],['promo'],[('cash',550000)],S(deposit=50000,total=550000),None,None),
335:R('Ойша','14:05',[('Акция Подмышки + Бикини',200000)],['promo'],[('cash',200000)],S(pledge=300000,method='transfer',total=500000),None,N('30.12.2026','14:00','Комплекс 6')),
}
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
for cid,body in C.items():
    owner,loc,h,nt=st.db.execute('select owner,location,history,next_text from auto_cases where id=?',(cid,)).fetchone()
    h=json.loads(h); parsed=expand_report(body)
    mem=memory_context(st,owner,loc,nt,h,relevant_only=True)
    cp.remember_reviewed(nt,parsed,owner=owner,location=loc,reviewer='claude-manual-2026-12-09',history=h,memories=mem)
    print(cid,'ok',parsed['client'],parsed['next_service'],parsed['next_visit'])

if 'plan' in sys.argv:
    from datetime import date
    from rules import build_plan
    from visit_addons import split_addons
    for cid,body in C.items():
        loc=st.db.execute('select location from auto_cases where id=?',(cid,)).fetchone()[0]
        p=expand_report(body)
        pl=build_plan(p,date(2026,12,8),loc)
        print(cid,'Q:',pl.questions,'| steps:',[s.kind if hasattr(s,'kind') else s.args.get('service') if False else s.__dict__.get('action',s.__dict__.get('name')) for s in pl.steps])

if 'requeue' in sys.argv:
    for cid in [int(x) for x in sys.argv[sys.argv.index('requeue')+1:]]:
        owner,loc,h,state=st.db.execute('select owner,location,history,state from auto_cases where id=?',(cid,)).fetchone()
        h=json.loads(h); nt='Повтори'
        mem=memory_context(st,owner,loc,nt,h,relevant_only=True)
        cp.remember_reviewed(nt,expand_report(C[cid]),owner=owner,location=loc,reviewer='claude-manual-2026-12-09',history=h,memories=mem)
        with st.db: st.db.execute("update auto_cases set state='queued',next_text=?,retry_after=0,notified=0 where id=?",(nt,cid))
        print('requeued',cid,'from',state)
