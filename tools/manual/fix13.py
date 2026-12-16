# Owner 13.12 «Закрывай визиты»: finish bot-blocked visits by hand.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
async def att1(a,loc,rid):
    r=await a._raw_record(rid)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{loc}/{rid}',json=body)
async def del_goods(loc,rid,ids):
    a=Altegio(location_id=loc)
    for i in ids: await a._request('DELETE',f'/storage_operations/goods_transactions/{loc}/{i}')
    r=await a._raw_record(rid); print('goods left',[g['title'] for g in r.get('goods_transactions') or []])
async def mohinur():
    loc,rid=1309808,683394533; a=Altegio(location_id=loc); raw=await a._raw_record(rid)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    s=await a._sale(doc)
    for m in s['payment_methods']:
        if m.get('slug')!='account': print({k:m.get(k) for k in ('slug','is_applicable','applicable_amount','applicable_count','loyalty_abonement_id','loyalty_certificate_id')},(m.get('loyalty_abonement') or m.get('loyalty_certificate') or {}).get('number'))
    if 'go' not in sys.argv: return
    ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('loyalty_abonement_id')==5927679 and m.get('is_applicable')]
    assert len(ab)==1
    await a._request('POST',f'/locations/{loc}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':5927679},'number':ab[0]['loyalty_abonement']['number']}})
    s=await a._sale(doc)
    ce=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_certificate' and m.get('loyalty_certificate_id')==3456682 and m.get('is_applicable')]
    assert len(ce)==1, 'cert'
    await a._request('POST',f'/locations/{loc}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':3456682},'number':ce[0]['loyalty_certificate']['number'],'amount':1190000}})
    s=await a._sale(doc)
    cash=[m for m in s['payment_methods'] if m.get('slug')=='account' and (m.get('account') or {}).get('is_cash') and m.get('is_applicable')]
    print('cash applicable',[m.get('applicable_amount') for m in cash])
    assert len(cash)==1 and cash[0]['applicable_amount']>=1200000
    await a._request('POST',f'/locations/{loc}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':cash[0]['account_id']},'amount':1200000}})
    await att1(a,loc,rid)
    s=await a._sale(doc); r=await a._raw_record(rid); l=await client_loyalty(a,raw['client']['id'])
    print('att',r['attendance'],'pays',[p['amount'] for p in s['state']['payment_transactions']],'loy',[(t.get('amount')) for t in s['state']['loyalty_transactions']],'AB',[(m['id'],m.get('united_balance_services_count')) for m in l['abonements']])
async def main():
    if sys.argv[1]=='del': await del_goods(int(sys.argv[2]),int(sys.argv[3]),[int(x) for x in sys.argv[4:] if x.isdigit()])
    if sys.argv[1]=='moh': await mohinur()
asyncio.run(main())
