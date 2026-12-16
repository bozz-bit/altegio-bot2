# Owner rule: after 23:00 a visit with no report is a no-show. Sets attendance -1 for named 14.12 records with no payments.
import asyncio,sys
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv('.env')
from datetime import date
from altegio import Altegio
T={1313025:[('10:20','Шохиста'),('14:30','Севинч'),('15:00','Жасмина'),('16:20','Сабина')]}
async def main():
    for loc,items in T.items():
        a=Altegio(location_id=loc)
        for ap in await a.list_appointments(date(2026,12,14)):
            raw=await a._raw_record(ap.id); t=raw['datetime'][11:16]; nm=(raw.get('client') or {}).get('name','')
            if not any(t==tt and nm.startswith(n) for tt,n in items) or raw['attendance'] not in (0,2): continue
            if 'ожидан' in (raw.get('staff') or {}).get('name','').lower(): continue
            doc=[d['id'] for d in raw['documents'] if d.get('type_id')==7]
            if doc:
                s=await a._sale(doc[0]); assert not s['state']['payment_transactions'] and not s['state']['loyalty_transactions'],(loc,nm)
            body={'staff_id':raw['staff_id'],'services':[{'id':x['id'],'cost':x['cost'],'first_cost':x['first_cost'],'discount':x['discount']} for x in raw['services']],
                  'client':{'id':raw['client']['id']} if raw['client'].get('id') else None,'datetime':raw['datetime'],'seance_length':raw['seance_length'],'comment':raw.get('comment') or '','attendance':-1,
                  'save_if_busy':True,'send_sms':False,'sms_remain_hours':0,'email_remain_hours':0}
            if body['client'] is None: del body['client']
            try: await a._request('PUT',f'/record/{loc}/{ap.id}',json=body)
            except Exception as e: print('ERR',loc,ap.id,nm,str(e)[:80]); continue
            print(loc,ap.id,t,nm,'att',(await a._raw_record(ap.id))['attendance'])
asyncio.run(main())
