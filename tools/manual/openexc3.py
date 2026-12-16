# One-off: owner approved in chat 12.12 «Да, открывай» (Ойша) — below-1/3 openings for these exact visits.
import asyncio,sys,os,time,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from zoneinfo import ZoneInfo
import membership_purchase as mp
from storage import Store
from auto_closing import AutoCloser
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
def S(deposit=None,pledge=None,method=None,total=None,debt=None,prepay=None,before=None):
    return dict(deposit=deposit,pledge=pledge,method=method,total=total,debt=debt,prepay=prepay,before=before)
def AB(name,total=None,session=None,price=None,cert=None):return dict(name=name,total=total,session=session,price=price,cert=cert)
def N(date,time,service):return dict(date=date,time=time,service=service)
def R(D,name,time,services=(),flags=(),pay=(),sums=None,ab=None,next=None):
    return dict(name=name,time=time,date=D,services=[dict(n=n,p=p) for n,p in services],flags=list(flags),
                pay=[dict(m=m,a=a) for m,a in pay],sums=sums,ab=ab,next=next,learn=[],ask=[])
NEW=['ab','new']
C={
620:(688121483,2662000,R('12.12.2026','ойша','16:30',[],NEW,[('cash',887000)],S(total=887000,debt=1775000),AB('Комплекс 1',5,1,2662000),N('10.01.2027','14:00','Комплекс 1'))),
}
APPROVED={appt:price for appt,price,_ in C.values()}
orig=mp.verified_opening_exception
def approve(spec,appt,kind,price,paid):
    if APPROVED.get(appt.id)==price and 'opening_payment_override' not in spec:
        spec['opening_payment_override']=dict(location=appt.location_id,appointment=appt.id,client=appt.client_id,
            type=kind['id'],price=price,paid=paid,visit_date=appt.dt.date().isoformat(),
            approval='Owner approved in chat 12.12.2026: «Да, открывай» (Ойша, 887 000)')
    return orig(spec,appt,kind,price,paid)
mp.verified_opening_exception=approve
async def main():
    st=Store('data/bot.sqlite3');cp=CachedParser(st.db)
    for cid in map(int,sys.argv[1:]):
        appt,price,body=C[cid]
        owner,loc,nt=st.db.execute('select owner,location,next_text from auto_cases where id=?',(cid,)).fetchone()
        p=expand_report(body)
        cp.remember_reviewed(nt,p,owner=owner,location=loc,reviewer='claude-manual-2026-12-12',history=[],
                             memories=memory_context(st,owner,loc,nt,[],relevant_only=True))
        with st.db: st.db.execute("update auto_cases set state='queued',question=NULL,history='[]',retry_after=? where id=?",(time.time()+86400*365,cid))
        ac=AutoCloser(st,None,{owner},ZoneInfo(os.getenv("BUSINESS_TIMEZONE","Asia/Qyzylorda")))
        await ac.process(ac.queue.case(cid))
        print(cid,st.db.execute('select state,question,result from auto_cases where id=?',(cid,)).fetchone())
asyncio.run(main())
