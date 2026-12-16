# One-off (owner 13.12 «пока эти филиалы закрой»): close 12.12 in branches not connected to the bot. Branches are NOT added to the bot.
import asyncio,os,sys,time
sys.path.insert(0,'.');sys.path.insert(0,'C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad')
from dotenv import load_dotenv; load_dotenv('.env')
from zoneinfo import ZoneInfo
import locations
from br12 import B
for loc in B: locations.LOCATIONS.setdefault(loc,f'Lalaser Land {loc}')
import auto_closing
CUR={}
async def _pick(parsed,alt,today):
    return await alt.get_appointment(CUR['ap'])
auto_closing.match_report=_pick
import membership_purchase as mp
# Owner approved 13.12 «Да, открывай»: Дилшода (Чиланзар, 678607127) Комплекс 4 х3 at 2 200 000 instead of 2 287 020.
_orig=mp.purchase_offer
async def _po(alt,appt,spec,loyalty):
    if appt.id==678607127 and 'price_override' not in spec:
        spec['price_override']={'type':468222,'expected_price':2287020,'price':2200000}
    return await _orig(alt,appt,spec,loyalty)
mp.purchase_offer=_po
from storage import Store
from auto_closing import AutoCloser
from parser_cache import CachedParser
from parser_wire import expand_report
from learning import memory_context
from telethon import TelegramClient
OWNER=789661700
SP='C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/'
async def main():
    want=[int(x) for x in sys.argv[1:]]
    tg=TelegramClient(SP+'tg-copy',int(os.getenv('TELEGRAM_API_ID')),os.getenv('TELEGRAM_API_HASH').strip(),receive_updates=False)
    await tg.connect()
    st=Store('data/bot.sqlite3');cp=CachedParser(st.db)
    ac=AutoCloser(st,None,{OWNER},ZoneInfo(os.getenv("BUSINESS_TIMEZONE","Asia/Qyzylorda")))
    for loc,(group,C) in B.items():
        for mid,v in C.items():
            ap,body=v[0],v[1]; suffix=v[2] if len(v)>2 else ''; CUR['ap']=ap
            if want and mid not in want and loc not in want: continue
            text=(await tg.get_messages(group,ids=8810 if mid==88102 else mid)).message+suffix
            key=f'group:{group}:{mid}'
            with st.db:
                st.db.execute('''INSERT OR IGNORE INTO auto_cases(source_key,watch_id,owner,chat,location,day,next_text,updated,history,retry_after)
                  VALUES (?,NULL,?,?,?,?,?,?,'[]',?)''',(key,OWNER,OWNER,loc,'2026-12-12',text,time.time(),time.time()+86400*365))
                cid=st.db.execute('select id from auto_cases where source_key=?',(key,)).fetchone()[0]
                st.db.execute("update auto_cases set state='queued',history='[]',question=NULL,next_text=?,retry_after=? where id=? and state not in ('done','archived')",(text,time.time()+86400*365,cid))
            cp.remember_reviewed(text,expand_report(body),owner=OWNER,location=loc,reviewer='claude-manual-2026-12-12',history=[],
                                 memories=memory_context(st,OWNER,loc,text,[],relevant_only=True))
            case=ac.queue.case(cid)
            if case['state']!='queued': print(mid,cid,'skip',case['state']); continue
            try: await ac.process(case)
            except Exception as e: print('EXC',mid,repr(e)[:200])
            r=st.db.execute('select state,appointment,question,result from auto_cases where id=?',(cid,)).fetchone()
            print('==',loc,mid,cid,body['name'],r[0],'appt',r[1],'(ожид',ap,')');print('  Q:',(r[2] or '')[:300].replace('\n',' '));print('  R:',(r[3] or '')[:600].replace('\n',' | '))
    await tg.disconnect()
asyncio.run(main())
