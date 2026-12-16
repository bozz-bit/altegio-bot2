import sys,json
sys.path.insert(0,'.')
src=open('C:/Users/balnu/AppData/Local/Temp/claude/s/360710657085/scratchpad/review9.py',encoding='utf-8').read()
exec(src.split('st=Store')[0])
from storage import Store
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
cid=int(sys.argv[1]); body=dict(C[cid]); body.update(json.loads(sys.argv[2]) if len(sys.argv)>2 else {})
owner,loc,h,nt=st.db.execute('select owner,location,history,next_text from auto_cases where id=?',(cid,)).fetchone(); h=json.loads(h)
cp.remember_reviewed(nt,expand_report(body),owner=owner,location=loc,reviewer='claude-manual-2026-12-09',history=h,
                     memories=memory_context(st,owner,loc,nt,h,relevant_only=True))
with st.db: st.db.execute("update auto_cases set state='queued',retry_after=0,notified=0 where id=?",(cid,))
print('requeued',cid,body['name'],body['time'])
