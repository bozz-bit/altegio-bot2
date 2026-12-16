# Наманган 13.12 Динара: membership session (Комплекс 3) + «Станок» 5 000 cash — a combination the bot does not run.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from visit_addons import ensure_addons
from loyalty_data import client_loyalty
LOC,RID,AMT=1309806,684713131,5000
async def main():
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID)
    ap=await ensure_addons(a,ap,Store('data/bot.sqlite3'),[{'name':'Станок','price':AMT}])
    raw=await a._raw_record(RID); doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    s=await a._sale(doc); print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']])
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]
    print('ab',[(m['loyalty_abonement_id'],(m.get('loyalty_abonement') or {}).get('number')) for m in ab])
    assert len(ab)==1 and ab[0]['loyalty_abonement_id']==5781610
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ab[0]['loyalty_abonement_id']},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    s=await a._sale(doc)
    cash=[m for m in s['payment_methods'] if m.get('slug')=='account' and (m.get('account') or {}).get('is_cash') and m.get('is_applicable')]
    print('due',[m.get('applicable_amount') for m in cash]); assert len(cash)==1 and cash[0].get('applicable_amount')==AMT
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':cash[0]['account_id']},'amount':AMT}})
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    r=await a._raw_record(RID); s=await a._sale(doc); l=await client_loyalty(a,ap.client_id)
    print('att',r['attendance'],'pays',[p['amount'] for p in s['state']['payment_transactions']],'AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']])
asyncio.run(main())
