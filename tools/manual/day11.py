import asyncio,sys,sqlite3
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from locations import short_title
LOCS=[1357306,1357307,1364297,1302760,1304220,1309806,1309808,1323705,1328749,1339453,1345570,1345874,1350398,1350399,1350406]
async def one(loc):
    a=Altegio(location_id=loc);out=[]
    try: r=(await a._request('GET',f'/records/{loc}',params={'start_date':'2026-12-11','end_date':'2026-12-11','count':300}))['data']
    except Exception as e: return loc,['ERR '+str(e)[:80]]
    for x in sorted(r,key=lambda x:x['datetime']):
        if x.get('deleted') or x.get('attendance')==-1: continue
        cl=x.get('client') or {}
        line=f"{x['datetime'][11:16]} {x['id']} {cl.get('name')} att{x['attendance']} pf{x.get('paid_full')} {[(s['title'],s['cost']) for s in x['services']]} {repr((x.get('comment') or '')[:70])}"
        if cl.get('id'):
            for t in range(2):
                try:
                    l=await client_loyalty(a,cl['id'])
                    ab=[(m['id'],m['type']['title'],m.get('united_balance')) for m in l['abonements']]
                    ce=[c['balance'] for c in l['certificates'] if c['balance']]
                    line+=f"\n        AB {ab} CERT {ce}";break
                except Exception: pass
        out.append(line)
    return loc,out
async def main():
    for loc,out in await asyncio.gather(*[one(l) for l in LOCS]):
        print('==',loc,short_title(loc))
        for o in out: print('  ',o)
asyncio.run(main())
