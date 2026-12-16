# One-off: owner approved 11.12 opening below 1/3 for exact visits (chat: «Разрешаю открыть»).
import asyncio,sys,os,time,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from zoneinfo import ZoneInfo
import membership_purchase as mp
from storage import Store
from auto_closing import AutoCloser
APPROVED={687627548:(6227900,1795000),682112958:(6227900,1200000)}  # Юлдуз Gold, Малика Бухара
orig=mp.verified_opening_exception
def approve(spec,appt,kind,price,paid):
    if appt.id in APPROVED and APPROVED[appt.id]==(price,paid) and 'opening_payment_override' not in spec:
        spec['opening_payment_override']=dict(location=appt.location_id,appointment=appt.id,client=appt.client_id,
            type=kind['id'],price=price,paid=paid,visit_date=appt.dt.date().isoformat(),
            approval='Owner approved in chat 11.12.2026: «Разрешаю открыть»')
    return orig(spec,appt,kind,price,paid)
mp.verified_opening_exception=approve
async def main():
    st=Store('data/bot.sqlite3')
    for cid in map(int,sys.argv[1:]):
        c=st.db.execute('select owner from auto_cases where id=?',(cid,)).fetchone()
        ac=AutoCloser(st,None,{c[0]},ZoneInfo(os.getenv("BUSINESS_TIMEZONE","Asia/Qyzylorda")))
        owner,loc,nt=st.db.execute('select owner,location,next_text from auto_cases where id=?',(cid,)).fetchone()
        name={421:'Юлдуз',449:'Малика'}[cid]
        body=[b for b, in st.db.execute("select body from parser_reviews where reviewer='claude-manual-2026-12-10' order by created desc limit 10") if name in b][0]
        with st.db: st.db.execute("update auto_cases set state='queued',question=NULL,history='[]',retry_after=? where id=?",(time.time()+86400*365,cid))
        from parser_cache import CachedParser
        from learning import memory_context
        CachedParser(st.db).remember_reviewed(nt,json.loads(body),owner=owner,location=loc,reviewer='claude-manual-2026-12-10',history=[],
            memories=memory_context(st,owner,loc,nt,[],relevant_only=True))
        await ac.process(ac.queue.case(cid))
        print(cid,st.db.execute('select state,question,result from auto_cases where id=?',(cid,)).fetchone())
asyncio.run(main())
