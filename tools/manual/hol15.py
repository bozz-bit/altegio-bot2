# Холида (Бухара) 15.12: report «1 с 3/5 - 3 432 000», пред 300к cert + перевод 1 044 000, ост 2 088 000 → service Комплекс 3, open Комплекс 3 х5, redeem 1.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from storage import Store
from loyalty_data import client_loyalty
from visit_goods import append, product_line, read
from visit_service_correction import replace_single_service
LOC,RID,GOOD,PRICE,STAFF,CERT,ACC=1309808,682800869,24603735,3432000,2871076,3452406,2654571
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and not raw.get('goods_transactions')
    ap=await replace_single_service(a,ap,Store('data/bot.sqlite3'),expected_id=11855867,expected_price=1085000,service_id=11855875,price=780000,
        approval='Owner rule: report service matches catalog Комплекс 3 х5 3 432 000 — change and close')
    st=[x for x in (await a._request('GET',f'/storages/{LOC}'))['data'] if x.get('for_sale')==1]; assert len(st)>=1,st
    code=str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{GOOD}'))['data']['code'])
    p={'product':GOOD,'unit':216760,'storage':st[0]['id'],'staff':STAFF}
    await append(a,ap,await read(a,ap),[product_line(p,PRICE,code)])
    print('due after AB',await due(a,doc))
    l=await client_loyalty(a,raw['client']['id']); c=[x for x in l['certificates'] if x['id']==CERT][0]
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':CERT},'amount':300000,'number':c.get('number')}})
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':1044000}})
    s=await a._sale(doc); ab=[m for m in s['payment_methods'] if m.get('slug')=='loyalty_abonement' and m.get('is_applicable')]
    print('ab methods',[(m['loyalty_abonement_id'],(m.get('loyalty_abonement') or {}).get('number')) for m in ab])
    assert len(ab)==1,ab
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_abonement','loyalty_abonement_id':ab[0]['loyalty_abonement_id']},'number':(ab[0].get('loyalty_abonement') or {}).get('number')}})
    d=await due(a,doc); print('left',d)
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    l=await client_loyalty(a,raw['client']['id'])
    print('att',(await a._raw_record(RID))['attendance'],'AB',[(m['id'],m['type']['title'],m.get('balance_string')) for m in l['abonements']])
asyncio.run(main())
