import asyncio,sys,sqlite3,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
db=sqlite3.connect('data/bot.sqlite3')
ids=[int(x) for x in sys.argv[1:]]
q="select id,location,appointment from auto_cases where day='2026-12-14' and state!='done'"+(f" and id in ({','.join(map(str,ids))})" if ids else '')
rows=db.execute(q).fetchall()
async def recs(loc):
    a=Altegio(location_id=loc)
    r=(await a._request('GET',f'/records/{loc}',params={'start_date':'2026-12-14','end_date':'2026-12-14','count':300}))['data']
    return a,r
async def main():
    cache={}
    for cid,loc,ap in sorted(rows,key=lambda x:(x[1],x[0])):
        if loc not in cache: cache[loc]=await recs(loc)
        a,rs=cache[loc]
        q2,nt,sk=db.execute('select question,next_text,source_key from auto_cases where id=?',(cid,)).fetchone()
        print('#####',cid,loc,'appt',ap,sk);print('  TEXT:',(nt or '').replace(chr(10),' / '));print('  Q:',(q or '').replace(chr(10),' ') if (q:=q2) else '')
        sel=[x for x in rs if x['id']==ap] if ap else []
        if not sel: print('  (no record matched)')
        for x in sel:
            cl=x.get('client') or {}
            print(f"  {x['datetime'][11:16]} {x['id']} {cl.get('name')} {cl.get('phone')} staff={x['staff_id']} {x.get('staff',{}).get('name')} att{x['attendance']} pf{x.get('paid_full')} {[(s['title'],s['cost']) for s in x['services']]} {repr((x.get('comment') or '')[:80])}")
            if cl.get('id'):
                for t in range(3):
                    try:
                        l=await client_loyalty(a,cl['id'])
                        for m in l['abonements']: print('    AB',m['id'],m['type']['title'],'bal',m.get('united_balance'),'num',m.get('number'),'created',m.get('created_date'),'price',m['type'].get('cost') or m.get('cost'))
                        for c in l['certificates']:
                            if c['balance']: print('    CERT',c['id'],c['type']['title'] if c.get('type') else '',c['balance'])
                        break
                    except Exception as e: await asyncio.sleep(2)
asyncio.run(main())
