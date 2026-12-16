# Насиба 1304220 rec 688125608: owner 16.12 «Да, закрывай». Redeem AB 5788550, attend, pay AB debt: cash 605000 + old cert 3450107 605000.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from financial_context import financial_context
LOC,RID,ABID,ACC,CERT=1304220,688125608,5788550,2642834,3450107
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=LOC); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    fin=await financial_context(a,raw,ABID,None,None); print('debt before',fin['debt']); assert fin['debt']==1807000
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]
    assert len(ab)==1 and ab[0]['loyalty_abonement_id']==ABID
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ABID},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    d=await due(a,doc); print('due after redeem',d); assert d==0
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    try: await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    except Exception as e: print('PUT att ERR',repr(e)[:200])
    pdoc=fin['purchase_document']
    l=await client_loyalty(a,r['client']['id']); c=[c for c in l['certificates'] if c['id']==CERT][0]; assert c['balance']==605000
    await a._request('POST',f'/locations/{LOC}/sale/{pdoc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':CERT},'amount':605000,'number':c.get('number')}})
    await a._request('POST',f'/locations/{LOC}/sale/{pdoc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':605000}})
    raw=await a._raw_record(RID); fin=await financial_context(a,raw,ABID,None,None); l=await client_loyalty(a,r['client']['id'])
    print('att',raw['attendance'],'debt after',fin['debt'],'AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']],'certs',[(c['id'],c['balance']) for c in l['certificates'] if c['balance']])
asyncio.run(main())
