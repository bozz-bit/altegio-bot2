# Owner 14.12 «с любого спиши»: Сугдиена (Gold) 13.12 Зона ХL 411 000 paid earlier — take it from certificate 3288137 (442 000).
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from altegio import Altegio
LOC,RID,CERT,AMT=1350398,688221191,3288137,411000
async def main():
    a=Altegio(location_id=LOC); raw=await a._raw_record(RID)
    doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7][0]; s=await a._sale(doc)
    assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions']
    m=[x for x in s['payment_methods'] if x.get('slug')=='loyalty_certificate' and x.get('loyalty_certificate_id')==CERT]
    assert len(m)==1 and m[0].get('applicable_amount')==AMT
    await a._request('POST',f'/locations/{LOC}/sale/{doc}/payment',json={'payment':{'method':{'slug':'loyalty_certificate','loyalty_certificate_id':CERT},'amount':AMT}})
    s=await a._sale(doc); due=[x.get('applicable_amount') for x in s['payment_methods'] if x.get('slug')=='account'][0]
    print('loyalty',[t['amount'] for t in s['state']['loyalty_transactions']],'due',due); assert due==0
    r=await a._raw_record(RID)
    body={'staff_id':r['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in r['services']],
          'client':{'id':r['client']['id']},'datetime':r['datetime'],'seance_length':r['seance_length'],'comment':r.get('comment') or '','attendance':1,
          'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
    await a._request('PUT',f'/record/{LOC}/{RID}',json=body)
    print('att',(await a._raw_record(RID))['attendance'])
asyncio.run(main())
