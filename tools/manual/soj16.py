# Сожида 1095098 rec 667872534: Зона L 332 000 = cert 3354081 50 000 (deposit) + transfer 282 000; attend; next 17.03 14:00.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
from loyalty_data import client_loyalty
L,R,ACC,CERT=1095098,667872534,2218806,3354081
async def due(a,doc):
    s=await a._sale(doc); return [m.get('applicable_amount') for m in s['payment_methods'] if m.get('slug')=='account'][0]
async def main():
    a=Altegio(location_id=L); r=await a._raw_record(R)
    doc=[d['id'] for d in r['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'] and await due(a,doc)==332000
    l=await client_loyalty(a,r['client']['id']); c=[c for c in l['certificates'] if c['id']==CERT][0]; assert c['balance']==50000
    await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':CERT},'amount':50000,'number':c.get('number')}})
    d=await due(a,doc); print('due',d); assert d==282000
    await a._request('POST',f'/locations/{L}/sale/{doc}/payment',json={'payment':{'method':{'slug':'account','account_id':ACC},'amount':282000}})
    r=await a._raw_record(R)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    try: await a._request('PUT',f'/record/{L}/{R}',json=body)
    except Exception as e: print('PUT ERR',repr(e)[:150])
    print('att',(await a._raw_record(R))['attendance'],'left',await due(a,doc))
asyncio.run(main())
