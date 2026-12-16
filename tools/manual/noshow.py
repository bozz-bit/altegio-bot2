import asyncio,sys,sqlite3,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from locations import short_title
APPLY=len(sys.argv)>1 and sys.argv[1]=='apply'
db=sqlite3.connect('data/bot.sqlite3')
locs=sorted({r[0] for r in db.execute('select location from watch_groups where enabled=1 and location not in (select location from ignored_locations)')})
SKIP={676565708:'Мадина 15:00 = отчёт Мадинабону 15:10',687232618:'есть оплаты 1 580 000'}
def reported(loc,day,name):
    key=(name or '').strip().split()[0][:4].lower() if name else ''
    if len(key)<3: return False
    for (b,) in db.execute("select body from watch_reports where location=? and substr(source_date,1,10) between ? and ?",(loc,day,day[:8]+'%02d'%(int(day[8:])+1))):
        if key in (b or '').lower(): return True
    return False
async def one(loc):
    a=Altegio(location_id=loc);out=[]
    staff={s['id']:s['name'] for s in (await a._request('GET',f'/company/{loc}/staff'))['data']}
    for day in ('2026-12-08','2026-12-09'):
        r=(await a._request('GET',f'/records/{loc}',params={'start_date':day,'end_date':day,'count':300}))['data']
        for x in r:
            if x.get('deleted') or x.get('attendance') not in (0,2): continue
            st=staff.get(x['staff_id'],'?')
            if 'ожидан' in st.lower(): continue
            name=(x.get('client') or {}).get('name')
            why=SKIP.get(x['id'])
            if not why and db.execute('select 1 from auto_cases where appointment=?',(x['id'],)).fetchone(): why='есть отчёт в боте'
            if not why and reported(loc,day,name): why='имя есть в отчётах группы'
            if not why:
                docs=[d for d in x.get('documents',[]) if d.get('type_id')==7]
                for d in docs:
                    for t in range(3):
                        try:
                            s=await a._sale(d['id']);break
                        except Exception: s=None
                    if s is None: why='не удалось проверить оплаты'
                    elif s['state']['payment_transactions'] or s['state']['loyalty_transactions']: why='есть оплаты'
            res=''
            if not why and APPLY:
                try:
                    await a._request('POST',f'/locations/{loc}/appointments/{x["id"]}/attendance',json={'attendance':-1})
                    res='att='+str((await a._raw_record(x['id']))['attendance'])
                except Exception as e: res='ОШИБКА '+type(e).__name__
            out.append((day[8:10],x['datetime'][11:16],name,st,x['attendance'],why or 'НЕ ПРИШЛА',res))
    return loc,out
async def main():
    for loc,out in await asyncio.gather(*[one(l) for l in locs]):
        print('==',short_title(loc))
        for o in sorted(out): print('  ',*o)
asyncio.run(main())
