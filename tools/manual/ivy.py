# Owner 13.12 «Закрывай визиты за 13.12»: finish case 701 (Ivy) after the bot blocked past step 1. Pledge 300k cert + transfer 550k.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from visit_checkout import bridge_products
from visit_goods import append, product_line, read
LOC,RID,CERT,PAY=1302760,685531644,300000,550000
async def main():
    go='go' in sys.argv
    a=Altegio(location_id=LOC); ap=await a.get_appointment(RID); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]
    s=await a._sale(doc); assert not s['state']['payment_transactions'] and not raw.get('goods_transactions')
    prods=await bridge_products(a,CERT,raw['staff_id'])
    print('certs',[p['amount'] for p in prods])
    print('methods',[(m.get('slug'),(m.get('account') or {}).get('title'),m.get('account_id'),(m.get('account') or {}).get('is_cash')) for m in s['payment_methods'] if m.get('slug')=='account'])
    if not go: return
    acc=int(sys.argv[2])
    codes=[str((await a._request('GET',f'/loyalty/generate_code/{LOC}/{p["product"]}'))['data']['code']) for p in prods]
    rec=await read(a,ap)
    await append(a,ap,rec,[product_line(p,p['amount'],n) for p,n in zip(prods,codes)])
    s=await a._sale(doc); print('items',[(i['title'],i.get('cost_to_pay_total')) for i in s['state']['items']])
    m=[m for m in s['payment_methods'] if m.get('account_id')==acc][0]; print('applicable',m.get('applicable_amount'))
    assert m.get('applicable_amount')==PAY
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':acc},'amount':PAY}})
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    r=await a._raw_record(RID); s=await a._sale(doc)
    print('att',r['attendance'],'pays',[p['amount'] for p in s['state']['payment_transactions']])
asyncio.run(main())
