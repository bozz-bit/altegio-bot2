# Owner 16.12: finish Наталья 683669525 (Мирзо): cert 150 000 already in card; redeem last AB session, pay 150 000 by card, attended.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
L,R,DOC,ACC,AB=1285968,683669525,781182535,2604944,5645831
def show(s):
    print(' items',[(i['id'],i.get('title')) for i in s['state']['items']])
    print(' pays',[(t['amount'],t.get('sale_item_type')) for t in s['state']['payment_transactions']],'loy',[(t.get('amount'),t.get('type_id'),t.get('sale_item_type')) for t in s['state']['loyalty_transactions']])
    print(' due',[m.get('applicable_amount') for m in s['payment_methods'] if m.get('account_id')==ACC])
async def main():
    a=Altegio(location_id=L); ap=await a.get_appointment(R)
    s=await a._sale(DOC); show(s)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]
    print('ab methods',[(m.get('loyalty_abonement_id'),m.get('applicable_amount')) for m in ab])
    assert len(ab)==1 and ab[0]['loyalty_abonement_id']==AB
    await a._request('POST',f'/locations/{L}/sale/{DOC}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':AB},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    s=await a._sale(DOC); show(s)
    d=[m.get('applicable_amount') for m in s['payment_methods'] if m.get('account_id')==ACC][0]; assert d==150000,d
    await a._request('POST',f'/locations/{L}/sale/{DOC}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':150000}})
    s=await a._sale(DOC); show(s)
    await a._request('POST',f'/locations/{L}/appointments/{R}/attendance',json={'attendance':1})
    r=await a._raw_record(R); print('att',r['attendance'],'pf',r.get('paid_full'))
    l=await client_loyalty(a,ap.client_id); print('AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']],'CERT',[(c['id'],c.get('balance')) for c in l['certificates']])
asyncio.run(main())
