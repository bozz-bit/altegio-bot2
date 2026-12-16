import sys,json,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from bot import Store
from parser_cache import CachedParser
from learning import memory_context
st=Store('data/bot.sqlite3'); cp=CachedParser(st.db)
for cid in sys.argv[1:]:
    r=st.db.execute('select owner,location,history,next_text,question from auto_cases where id=?',(int(cid),)).fetchone()
    owner,loc,h,nt,q=r; h=json.loads(h)
    print('='*20,cid,loc)
    for m in h: print(f"[{m['role']}] {m['content']}")
    print('[NEXT]',nt)
    # previous parse
    if len(h)>=2:
        mem=memory_context(st,owner,loc,h[-2]['content'],h[:-2],relevant_only=True)
        k=cp.key(h[-2]['content'],owner,loc,h[:-2],mem)
        row=st.db.execute('select body from parser_cache where key=?',(k,)).fetchone()
        print('[PREV PARSE]',row[0] if row else None)
