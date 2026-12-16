# Owner 14.12 «да но не надо в комменте писать»: Самарканд 1 memberships sold in another branch — session here, today's money as a certificate.
# Usage: cert13.py LOC RID AMOUNT (cash|ACCOUNT_ID) [go] [noab]  (noab: prepayment only, no membership session)
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
from visit_checkout import bridge_products
from visit_goods import append, product_line, read
LOC,RID,AMT=int(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3]); METHOD=sys.argv[4]
async def main():
    go='go' in sys.argv
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    s=await a._sale(doc); assert not s['state']['payment_transactions'] and len(s['state']['items'])==1
    prods=await bridge_products(a,AMT,raw['staff_id'])
    print('certs',[p['amount'] for p in prods])
    print('accounts',[(m.get('account_id'),(m.get('account') or {}).get('title'),(m.get('account') or {}).get('is_cash')) for m in s['payment_methods'] if m.get('slug')=='account'])
    if not go: return
    codes=[]
    for p in prods:
        codes.append(str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{p["product"]}'))['data']['code']))
    rec=await read(a,ap)
    await append(a,ap,rec,[product_line(p,p['amount'],n) for p,n in zip(prods,codes)])
    s=await a._sale(doc); print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']])
    if 'noab' not in sys.argv:
        ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]
        assert len(ab)==1
        await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ab[0]['loyalty_abonement_id']},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    s=await a._sale(doc)
    cash=[m for m in s['payment_methods'] if m.get('slug')=='account' and m.get('is_applicable') and ((m.get('account') or {}).get('is_cash') if METHOD=='cash' else str(m.get('account_id'))==METHOD)]
    print('due',[m.get('applicable_amount') for m in cash])
    assert len(cash)==1 and cash[0].get('applicable_amount')==AMT
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':cash[0]['account_id']},'amount':AMT}})
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    r=await a._raw_record(RID); s=await a._sale(doc); l=await client_loyalty(a,ap.client_id)
    print('att',r['attendance'],'pays',[p['amount'] for p in s['state']['payment_transactions']],'AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']],'certs',[(c['type']['title'],c['balance']) for c in l['certificates']])
asyncio.run(main())
