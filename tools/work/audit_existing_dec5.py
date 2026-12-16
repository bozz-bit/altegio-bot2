import asyncio,json,sys,sqlite3
from pathlib import Path
from datetime import date
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'repo'))
from dotenv import load_dotenv
load_dotenv(ROOT/'repo/.env')
from altegio import Altegio
from auto_closing import AutoQueue
from storage import Store
from loyalty_data import client_loyalty
from visit_closing import due
from price_book import identity
cases={126:(1760000,'transfer',2026,12,26,'09:30','Комплекс 1',None),127:(400000,'cash',2026,12,24,'12:30','Комплекс 1',200000),132:(50000,'cash',2027,1,21,'14:00','Комплекс 6',None),137:(793000,'transfer',2027,1,11,'14:00','Комплекс 4',None),138:(1000000,'transfer',2026,12,29,'19:00','Комплекс 6',450000),146:(900000,'transfer',2026,12,26,'14:00','Комплекс 1',300000)}
async def main():
 store=Store(str(ROOT/'repo/data/bot.sqlite3'));q=AutoQueue(store.db);out=[]
 for key,(money,method,year,month,day,clock,service,cert) in cases.items():
  c=q.case(key);a=Altegio(c['location']);request=a._request
  async def readonly(verb,*args,**kw):
   assert verb=='GET';return await request(verb,*args,**kw)
  a._request=readonly
  mapping={126:685929155,127:686835832,132:677891878,137:681827226,138:685754071,146:686329016}
  row={'id':key,'appointment':mapping[key],'location':c['location']}
  try:
   ap=await a.get_appointment(mapping[key]);raw=await a._raw_record(ap.id)
   assert ap.attendance==1,'Визит не отмечен пришедшим'
   docs=[d for d in raw.get('documents',[]) if d.get('type_id')==7 and d.get('record_id')==ap.id and d.get('company_id')==a.location_id]
   assert len(docs)==1,'Нет единственного документа визита'
   sale=await a._sale(docs[0]['id']);assert due(sale)==0,'У текущего визита осталась неоплаченная сумма'
   paid=sale['state']['payment_transactions'];assert sum(p['amount'] for p in paid)==money,'Сумма текущего визита отличается от отчёта'
   accounts=(await a._request('GET',f'/accounts/{a.location_id}'))['data'];matched={v['id'] for v in accounts if v.get('type_slug')==('cash' if method=='cash' else 'cashless')}
   assert all(p['account_id'] in matched for p in paid),'Способ оплаты отличается от отчёта'
   data=await client_loyalty(a,ap.client_id)
   if cert is not None:
    goods={i['id'] for i in sale['state']['items'] if i.get('good_id')}
    cards=[v for v in data['certificates'] if v.get('goods_transaction_id') in goods];assert sum(v['balance'] for v in cards)==cert,'Сумма сертификата текущего визита не подтверждена'
   if key==132:
    member=next(v for v in data['abonements'] if v['id']==5694648)
    assert member.get('united_balance',member.get('united_balance_services_count'))==2,'В отчёте указан бонус, но остаток после 4-го сеанса не подтверждает пакет 5+1'
   future=[r for r in await a.list_appointments(date(year,month,day)) if r.client_id==ap.client_id and r.dt.strftime('%H:%M')==clock and not r.deleted]
   assert len(future)==1 and future[0].attendance==0,'Нет единственной ожидающей следующей записи в указанное время'
   assert len(future[0].services)==1 and identity(future[0].services[0]['name'])==identity(service) and 'акци' not in future[0].services[0]['name'].lower(),'В следующей записи другая или акционная услуга'
   row.update(verified=True,client=ap.client_name,received=money,next_appointment=future[0].id,next_at=future[0].dt.isoformat())
   with store.db:store.db.execute('INSERT OR REPLACE INTO external_visit_checks(case_id,body) VALUES(?,?)',(key,json.dumps(row,ensure_ascii=False)))
   q.update(key,state='done',appointment=ap.id,question=None,result='✅ Визит уже закрыт вручную. Оплата и следующая запись сверены с отчётом; повторных операций нет.',notified=0)
   print('EXTERNAL_VERIFIED',key,ap.client_name,flush=True)
  except Exception as e:row.update(verified=False,error=str(e) or type(e).__name__);print('EXTERNAL_HOLD',key,str(e) or type(e).__name__,flush=True)
  out.append(row)
 (ROOT/'work/dec5-external-audit.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8');store.close()
asyncio.run(main())
