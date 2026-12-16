# Day stats per branch: new (promo) vs repeat clients. Usage: stats.py DAY OUT.json
import asyncio,sys,sqlite3,json,re
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from financial_context import item_debt
from loyalty_data import client_loyalty
DAY=sys.argv[1]
import datetime
NEXT=(datetime.date.fromisoformat(DAY)+datetime.timedelta(days=1)).isoformat()
db=sqlite3.connect('data/bot.sqlite3')
locs=sorted({r[0] for r in db.execute('select location from watch_groups where enabled=1')}|{1188295,1270080,1349845,1095098,1344725,1285968,1285969,1313023,1313025})
sem=asyncio.Semaphore(5)
def kind(title):
    t=(title or '').lower()
    if t.startswith('серт'): return 'cert'
    if re.search(r'(^|\s)[хx]\s?\d|абонем',t): return 'ab'
    return 'other'
async def req(a,*x,**k):
    for i in range(4):
        try:
            async with sem: return await a._request(*x,**k)
        except Exception as e:
            if i==3: raise
            await asyncio.sleep(2)
async def sale(a,d):
    for i in range(4):
        try:
            async with sem: return await a._sale(d)
        except Exception:
            if i==3: raise
            await asyncio.sleep(2)
async def one(loc):
    a=Altegio(location_id=loc); rows=[]
    try: recs=(await req(a,'GET',f'/records/{loc}',params={'start_date':DAY,'end_date':DAY,'count':300}))['data']
    except Exception as e: return loc,'ERR '+str(e)[:80]
    byc={}
    for r in recs:
        if (r.get('client') or {}).get('id') and not r.get('deleted') and r.get('attendance')==1: byc.setdefault(r['client']['id'],[]).append(r)
    for cid,rs in byc.items():
        new=any((s.get('title') or '').lower().startswith('акция') for r in rs for s in r['services'])
        docs={d['id'] for r in rs for d in r.get('documents',[]) if d.get('type_id')==7}
        money=prep=ab_n=ab_paid=0; ab_cert=False; info=[]
        certmap=None
        for d in docs:
            s=await sale(a,d); st=s['state']
            pays=st['payment_transactions']; money+=sum(p['amount'] for p in pays)
            own=[i for i in st['items'] if i.get('good_id') is not None and kind(i['title'])=='cert']
            if own and certmap is None:
                async with sem: l=await client_loyalty(a,cid,certificate_statuses=['active','redeemed','expired'])
                certmap={c.get('goods_transaction_id'):c['id'] for c in l['certificates']}; balmap={c['id']:int(float(c.get('balance') or 0)) for c in l['certificates']}
            owncert={certmap.get(i['id']) for i in own} if own else set()
            spent={}
            for t in st['loyalty_transactions']:
                if t.get('loyalty_certificate_id'): spent[t['loyalty_certificate_id']]=spent.get(t['loyalty_certificate_id'],0)+t.get('amount',0)
            oldcert=any(k not in owncert for k in spent)
            for i in st['items']:
                if i.get('good_id') is None: continue
                k=kind(i['title'])
                if k=='cert':
                    paid=i['cost_to_pay_total']-item_debt(s,i['id'])[0]
                    cidc=certmap.get(i['id']); left=min(max(0,paid-spent.get(cidc,0)),balmap.get(cidc,0))
                    prep+=left; info.append(('серт',i['title'],'оплачено',paid,'залог',left))
                elif k=='ab':
                    paid=i['cost_to_pay_total']-item_debt(s,i['id'])[0]; ab_n+=1; ab_paid+=paid; ab_cert=ab_cert or oldcert; info.append(('аб',i['title'],paid,'с предоплатой' if oldcert else ''))
        try:
            fut=(await req(a,'GET',f'/records/{loc}',params={'client_id':cid,'start_date':NEXT,'end_date':'2027-12-31','count':50}))['data']
            reb=any((f.get('client') or {}).get('id')==cid and not f.get('deleted') for f in fut)
        except Exception: reb=None
        rows.append(dict(name=rs[0]['client']['name'],time=rs[0]['datetime'][11:16],new=new,money=money,prep=prep,ab_n=ab_n,ab_paid=ab_paid,ab_cert=ab_cert,reb=reb,info=info))
    return loc,rows
async def main():
    res=await asyncio.gather(*[one(l) for l in locs])
    json.dump(res,open(sys.argv[2],'w',encoding='utf-8'),ensure_ascii=False,indent=1,default=str); print('ok',DAY)
asyncio.run(main())
