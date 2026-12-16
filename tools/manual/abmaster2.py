# Find memberships sold 08–12.12 paid by a prepayment certificate sold by another master.
import asyncio,sys,json
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import date,timedelta
from altegio import Altegio
from loyalty_data import client_loyalty
locs={l['id']:l['title'] for l in json.load(open('locations.json',encoding='utf-8'))}
locs.update({1188295:'Шахрисабз',1270080:'Самарканд 1',1313023:'Амира Темура',1313025:'Самарканд 3',1349845:'Сергели',1095098:'Фуркат',1344725:'Чиланзар',1285968:'Мирзо Улугбек',1285969:'Самарканд 2'})
async def tx(loc,tid):
    for l in [loc]+[x for x in locs if x!=loc]:
        try:
            t=(await Altegio(location_id=l)._request('GET',f'/storage_operations/goods_transactions/{l}/{tid}'))['data']
            if t and t.get('id')==tid: return l,t
        except Exception: pass
    return None,None
async def main():
    staff_names={}
    only=[int(x) for x in sys.argv[1:]]
    for loc,title in locs.items():
        if only and loc not in only: continue
        a=Altegio(location_id=loc)
        try: staff_names.update({int(s['id']):s['name'] for s in (await a._request('GET',f'/staff/{loc}'))['data']})
        except Exception: pass
        for k in range(5):
            d=date(2026,12,8)+timedelta(days=k)
            aps=None
            for _ in range(4):
                try: aps=await a.list_appointments(d); break
                except Exception as e: await asyncio.sleep(20)
            if aps is None: print('ERR list',loc,d,flush=True); continue
            for x in aps:
                if x.attendance!=1: continue
                await asyncio.sleep(0.4)
                try:
                    raw=await a._raw_record(x.id); docs=[z['id'] for z in raw.get('documents',[]) if z.get('type_id')==7]
                    if not docs: continue
                    s=await a._sale(docs[0])
                except Exception as e: print('ERR',loc,x.id,e,flush=True); continue
                goods={i['id']:i for i in s['state']['items'] if i['type']=='good' and not i['title'].startswith('Сертификат')}
                certs=[t for t in s['state']['loyalty_transactions'] if t.get('type_id')==8 and t.get('sale_item_id') in goods]
                if not certs: continue
                ab_t=(await a._request('GET',f'/storage_operations/goods_transactions/{loc}/{certs[0]["sale_item_id"]}'))['data']
                l=await client_loyalty(a,x.client_id,certificate_statuses=['redeemed','active'])
                for t in certs:
                    c=[z for z in l['certificates'] if z['id']==t['loyalty_certificate_id']]
                    gid=c[0].get('goods_transaction_id') if c else None
                    cl,ct=await tx(loc,int(gid)) if gid else (None,None)
                    am,cm=ab_t.get('master_id'),(ct or {}).get('master_id')
                    print(json.dumps({'loc':title,'day':str(d),'rid':x.id,'client':x.client_name,'ab':goods[t['sale_item_id']]['title'],'ab_item':t['sale_item_id'],
                        'ab_master':staff_names.get(am,am),'ab_master_id':am,'cert':t['loyalty_certificate_id'],'cert_amount':t['amount'],'cert_loc':locs.get(cl,cl),
                        'cert_master':staff_names.get(cm,cm),'cert_master_id':cm,'cert_date':(ct or {}).get('create_date'),'diff':am!=cm},ensure_ascii=False),flush=True)
asyncio.run(main())
